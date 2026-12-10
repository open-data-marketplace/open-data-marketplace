import re
from datetime import datetime
from pathlib import PurePosixPath
from typing import Annotated, Literal, Self
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from pydantic import (
    AfterValidator,
    BaseModel,
    ConfigDict,
    Field,
    JsonValue,
    SecretStr,
    StringConstraints,
    ValidationInfo,
    field_validator,
    model_validator,
)

from app.application_domains.schemas import ApplicationDomainReference
from app.connectors.duckdb_quack.configuration import (
    DuckDBQuackConnectionOptions,
    endpoint,
    local_host,
)
from app.connectors.models import ConnectorConfiguration
from app.connectors.mongodb.configuration import MongoDBConnectionOptions
from app.connectors.odbc.configuration import DSN_PATTERN, ODBCConnectionOptions
from app.connectors.oracle.configuration import OracleConnectionOptions
from app.connectors.postgresql.configuration import PostgreSQLConnectionOptions
from app.connectors.sql_server.configuration import SQLServerConnectionOptions
from app.soda.configuration import SodaConnectionOptions
from app.source_systems.connection_options import _RedactedConnectionModel
from app.source_systems.lineage_schemas import LineageOutcome, SourceLineageSettings
from app.source_systems.model import (
    SourceSystemSyncStatus,
    SourceSystemSyncTriggerType,
)
from app.source_systems.schedule_service import validate_cron
from app.unity_catalog.configuration import UnityCatalogConnectionOptions
from app.unity_catalog.runtime_schemas import RuntimeLineageOutcome
from app.unity_catalog.sql_warehouse.schemas import SqlWarehouseOutcome

Code = Annotated[
    str,
    StringConstraints(min_length=1, max_length=100, pattern=r"^[a-z][a-z0-9_]*$"),
]
Name = Annotated[str, StringConstraints(min_length=1, max_length=255)]
Environment = Annotated[str, StringConstraints(min_length=1, max_length=100)]
SourceSystemSortKey = Literal[
    "name", "source_type", "environment", "asset_count", "is_active", "updated_at"
]


def _require_http_url(value: str) -> str:
    # Rendered as a link in the client, so only web schemes are accepted.
    if not value.lower().startswith(("http://", "https://")) or " " in value:
        raise ValueError("must be an http or https URL")
    return value


HttpUrlText = Annotated[
    str, StringConstraints(max_length=2048), AfterValidator(_require_http_url)
]


class SourceSystemCodeAvailability(BaseModel):
    """Availability reveals no details about the source already using this code."""

    code: Code
    available: bool


class SourceSystemCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    code: Code
    name: Name
    source_type: Code
    description: str | None = None
    environment: Environment | None = None
    external_url: HttpUrlText | None = None
    application_owner_id: Annotated[int, Field(strict=True, gt=0)] | None = None
    # Null is an explicit enterprise capability; omission on update preserves the current association.
    data_domain_id: Annotated[int, Field(strict=True, gt=0)] | None = Field(
        default=None,
        description="Data domain ID, or null for Enterprise Shared Capability.",
    )
    # Application context can be assigned or explicitly cleared independently of Data Domain.
    application_domain_id: Annotated[int, Field(strict=True, gt=0)] | None = Field(
        default=None,
        description="Application domain ID, or null for No Application Domain.",
    )
    is_active: bool = True


class SourceSystemUpdate(BaseModel):
    """Partial update; omitted fields are unchanged, explicit null clears."""

    model_config = ConfigDict(extra="forbid")

    code: Code | None = None
    name: Name | None = None
    source_type: Code | None = None
    description: str | None = None
    environment: Environment | None = None
    external_url: HttpUrlText | None = None
    application_owner_id: Annotated[int, Field(strict=True, gt=0)] | None = None
    # Null is an explicit enterprise capability; omission on update preserves the current association.
    data_domain_id: Annotated[int, Field(strict=True, gt=0)] | None = Field(
        default=None,
        description="Data domain ID, or null for Enterprise Shared Capability.",
    )
    # Application context can be assigned or explicitly cleared independently of Data Domain.
    application_domain_id: Annotated[int, Field(strict=True, gt=0)] | None = Field(
        default=None,
        description="Application domain ID, or null for No Application Domain.",
    )
    is_active: bool | None = None


class SourceSystemSummary(BaseModel):
    model_config = ConfigDict(from_attributes=True, extra="forbid")

    id: int
    code: str
    name: str
    source_type: str
    environment: str | None
    is_active: bool


class SourceSystemCatalogueRead(SourceSystemSummary):
    # Resolve application context while preserving compatibility with older source records.
    application_domain_id: int | None = None
    application_domain_name: str | None = None
    # Null explicitly identifies an Enterprise Shared Capability for existing and new systems.
    data_domain_id: int | None = None
    # The resolved name lets readers distinguish a specific domain from enterprise sharing.
    data_domain_name: str | None = None
    description: str | None
    external_url: str | None
    application_owner_id: int | None
    asset_count: int
    created_at: datetime
    updated_at: datetime


class SourceSystemRead(SourceSystemCatalogueRead):
    # Configuration readers need the exact published snapshot currently governing this source.
    active_scan_policy_id: int | None = None


class PublicSourceSystemPageResponse(BaseModel):
    items: list[SourceSystemCatalogueRead]
    total: int


class SourceSystemPageResponse(BaseModel):
    items: list[SourceSystemRead]
    total: int


class SourceTypeOption(BaseModel):
    code: str
    name: str


class SourceSystemDataDomain(BaseModel):
    # Source-system selectors use canonical data-domain identities and names.
    model_config = ConfigDict(from_attributes=True)
    id: int
    name: str


class SourceSystemFilterOptions(BaseModel):
    source_types: list[SourceTypeOption]
    connector_configurations: list[ConnectorConfiguration] = Field(default_factory=list)
    environments: list[str]
    data_domains: list[SourceSystemDataDomain] = Field(default_factory=list)


def _require_password(value: SecretStr) -> SecretStr:
    if not value.get_secret_value().strip():
        raise ValueError("Password must not be blank")
    return value


Password = Annotated[SecretStr, AfterValidator(_require_password)]
ConnectionTimeout = Annotated[int, Field(gt=0, le=2**31 - 1)]


class MySQLConnectionOptions(_RedactedConnectionModel):
    model_config = ConfigDict(extra="forbid", strict=True, hide_input_in_errors=True)

    connect_timeout: ConnectionTimeout | None = None
    read_timeout: ConnectionTimeout | None = None
    write_timeout: ConnectionTimeout | None = None
    charset: Literal["utf8mb4", "utf8", "ascii", "latin1"] | None = None
    ssl_ca: (
        Annotated[
            str, StringConstraints(max_length=2048, pattern=r"^/[A-Za-z0-9_./-]+$")
        ]
        | None
    ) = None
    verify_server_certificate: bool = True
    include_system_databases: bool = False
    include_view_definitions: bool = False

    @field_validator("ssl_ca")
    @classmethod
    def require_local_ca_path(cls, value: str | None) -> str | None:
        if value is not None and ".." in PurePosixPath(value).parts:
            raise ValueError("ssl_ca must be an absolute local path without traversal")
        return value


def connection_options_model(
    code: str,
) -> (
    type[UnityCatalogConnectionOptions]
    | type[MongoDBConnectionOptions]
    | type[MySQLConnectionOptions]
    | type[PostgreSQLConnectionOptions]
    | type[SQLServerConnectionOptions]
    | type[ODBCConnectionOptions]
    | type[OracleConnectionOptions]
    | type[DuckDBQuackConnectionOptions]
    | type[SodaConnectionOptions]
):
    # Typed options remain explicit in OpenAPI; connector dispatch has one validation boundary.
    return {
        "soda": SodaConnectionOptions,
        "unity_catalog": UnityCatalogConnectionOptions,
        "postgresql": PostgreSQLConnectionOptions,
        "sql_server": SQLServerConnectionOptions,
        "odbc": ODBCConnectionOptions,
        "oracle": OracleConnectionOptions,
        "duckdb": DuckDBQuackConnectionOptions,
        "mariadb": MySQLConnectionOptions,
        "mongodb": MongoDBConnectionOptions,
    }.get(code, MySQLConnectionOptions)


def anonymous_connection(
    configuration: "SourceSystemConnectionRead | SourceSystemConnectionTest",
) -> bool:
    # Only a registered, explicitly selected no-credential mode may waive the source credential requirement.
    from app.connectors import create_default_registry

    profile = create_default_registry().configuration(configuration.connector_type)
    options = (
        configuration.connection_options_json.model_dump()
        if configuration.connection_options_json is not None
        else {}
    )
    mode = profile.authentication_mode(options) if profile is not None else None
    return mode is not None and mode.credential_kind == "none"


# Preserve the internal import used by older integrations while routing it through the generic contract.
anonymous_unity = anonymous_connection


Host = Annotated[
    str,
    StringConstraints(min_length=1, max_length=255, pattern=r"^[^\s/@?#]+$"),
]
Port = Annotated[int, Field(ge=1, le=65535)]
OptionalConnectionText = Annotated[str, StringConstraints(min_length=1, max_length=255)]
SslMode = Annotated[str, StringConstraints(min_length=1, max_length=100)]


class SourceSystemHostCheck(BaseModel):
    # Compare the same bare host values accepted by connection registration.
    host: Host


class SourceSystemHostCheckResult(BaseModel):
    # A warning never discloses another source's identity or settings.
    already_registered: bool


class SourceSystemConnectionCreate(_RedactedConnectionModel):
    """Set or replace configuration; an omitted password preserves credentials for an unchanged identity.

    The persistence caller must encrypt password separately, never model_dump it.
    """

    model_config = ConfigDict(
        extra="forbid",
        hide_input_in_errors=True,
        json_schema_extra={
            "examples": [
                {
                    "connector_type": "mysql",
                    "host": "mysql.example",
                    "port": 3306,
                    "database_name": "analytics",
                    "username": "metadata_reader",
                    "is_enabled": True,
                }
            ]
        },
    )

    connector_type: Code
    host: Host
    port: Port
    database_name: OptionalConnectionText | None = Field(
        default=None,
        description="Database name, or an Oracle service name (not a SID).",
    )
    username: Name = "metadata_reader"
    password: Password | None = Field(
        default=None,
        min_length=1,
        exclude=True,
        repr=False,
        description="Write-only password or authentication token. Omit to preserve the existing credential for an unchanged connection identity.",
        json_schema_extra={"writeOnly": True},
    )
    connection_options_json: (
        UnityCatalogConnectionOptions
        | DuckDBQuackConnectionOptions
        | OracleConnectionOptions
        | SQLServerConnectionOptions
        | ODBCConnectionOptions
        | PostgreSQLConnectionOptions
        | MongoDBConnectionOptions
        | MySQLConnectionOptions
        | SodaConnectionOptions
        | None
    ) = None
    ssl_mode: SslMode | None = None
    is_enabled: bool = False

    @model_validator(mode="after")
    def connector_options(self) -> Self:
        # A MySQL connection cannot accidentally accept REST transport options.
        if (
            self.connector_type in {"mysql", "mariadb", "mongodb"}
            and "username" not in self.model_fields_set
        ):
            raise ValueError("This connector requires an explicit username")
        options_type = connection_options_model(self.connector_type)
        if self.connector_type == "odbc" and (
            not DSN_PATTERN.fullmatch(self.host)
            or self.port != 1
            or self.database_name is not None
            or self.ssl_mode is not None
        ):
            # Endpoint, port, database and TLS are administered in the named DSN.
            raise ValueError(
                "ODBC requires a configured DSN name and DSN-managed endpoint settings"
            )
        if self.connector_type == "soda":
            # Soda stores only its HTTPS endpoint and encrypted API credential, never scan options.
            if (
                not re.fullmatch(
                    r"[A-Za-z0-9](?:[A-Za-z0-9.-]{0,251}[A-Za-z0-9])?",
                    self.host,
                )
                or self.database_name is not None
                or self.ssl_mode is not None
            ):
                raise ValueError(
                    "Soda requires an HTTPS hostname without database or scan options"
                )
            # Existing combined credentials retain their marker; new connections store the API key ID separately.
            if "username" not in self.model_fields_set:
                self.username = "token"
            elif not re.fullmatch(r"[^\s:]+", self.username):
                raise ValueError("Soda API Key ID must not contain spaces or a colon")
            # Omission means a credential-only save; an explicit empty selection clears it.
            if self.connection_options_json is not None:
                options = SodaConnectionOptions.model_validate(
                    self.connection_options_json.model_dump(exclude_unset=True)
                )
                self.connection_options_json = (
                    options
                    if options.business_rule_mapping or options.target_connections
                    else None
                )
        if self.connector_type == "oracle":
            from app.connectors.oracle.configuration import validate_service_address

            validate_service_address(self.host, self.database_name or "")
        if self.connector_type in {
            "postgresql",
            "sql_server",
            "oracle",
            "mariadb",
            "mongodb",
        }:
            if (
                not self.database_name
                or not self.username
                or (
                    self.connector_type in {"sql_server", "oracle"}
                    and "username" not in self.model_fields_set
                )
            ):
                raise ValueError(
                    "This database connector requires a database name and explicit username"
                )
        if (
            self.connector_type in {"sql_server", "oracle", "duckdb"}
            and self.ssl_mode is not None
        ):
            raise ValueError("This connector does not use the generic SSL mode field")
        if self.connector_type == "postgresql":
            from pydantic import TypeAdapter

            from app.connectors.postgresql.configuration import PostgreSQLSSLMode

            TypeAdapter(PostgreSQLSSLMode).validate_python(
                self.ssl_mode or "verify-full"
            )
        if self.connection_options_json is not None:
            self.connection_options_json = options_type.model_validate(
                self.connection_options_json.model_dump(exclude_unset=True)
            )
        if self.connector_type == "unity_catalog" and isinstance(
            self.connection_options_json, UnityCatalogConnectionOptions
        ):
            from app.unity_catalog.configuration import validate_runtime_host

            validate_runtime_host(self.host, self.connection_options_json)
        if self.connector_type == "duckdb":
            # Tokens reuse encrypted credentials; no SQL username or local database path is accepted.
            endpoint(self.host, self.port)
            self.username = "token"
            options = DuckDBQuackConnectionOptions.model_validate(
                self.connection_options_json.model_dump()
                if self.connection_options_json
                else {}
            )
            if not options.tls and (
                not local_host(self.host) or options.ssl_fingerprint
            ):
                raise ValueError(
                    "Plain Quack transport is restricted to localhost without a TLS fingerprint"
                )
            self.connection_options_json = options
        return self

    @field_validator("password")
    @classmethod
    def require_password_when_supplied(cls, value: SecretStr | None) -> SecretStr:
        if value is None:
            raise ValueError("Omit password to preserve existing credentials")
        return value


class SourceSystemConnectionUpdate(_RedactedConnectionModel):
    """Non-secret patch; password changes are not supported by this schema."""

    model_config = ConfigDict(extra="forbid", hide_input_in_errors=True)

    connector_type: Code | None = None
    host: Host | None = None
    port: Port | None = None
    database_name: OptionalConnectionText | None = Field(
        default=None,
        description="Database name, or an Oracle service name (not a SID).",
    )
    username: Name | None = None
    connection_options_json: (
        UnityCatalogConnectionOptions
        | DuckDBQuackConnectionOptions
        | OracleConnectionOptions
        | SQLServerConnectionOptions
        | ODBCConnectionOptions
        | PostgreSQLConnectionOptions
        | MongoDBConnectionOptions
        | MySQLConnectionOptions
        | None
        | SodaConnectionOptions
    ) = None
    ssl_mode: SslMode | None = None
    is_enabled: bool | None = None

    @model_validator(mode="after")
    def reject_nulls(self) -> Self:
        for field in ("connector_type", "host", "port", "username", "is_enabled"):
            if field in self.model_fields_set and getattr(self, field) is None:
                raise ValueError(f"{field} cannot be null")
        return self


class SourceSystemConnectionTest(SourceSystemConnectionCreate):
    """Unsaved connector configuration, never persisted by the test operation."""

    password: SecretStr = Field(
        default=SecretStr(""),
        exclude=True,
        repr=False,
        json_schema_extra={"writeOnly": True},
    )

    @model_validator(mode="after")
    def require_connector_credential(self) -> Self:
        # Anonymous local REST testing is explicit; MySQL and bearer connections still require a credential.
        anonymous = anonymous_connection(self)
        if not anonymous and not self.password.get_secret_value().strip():
            raise ValueError("This connector requires a credential")
        return self


class SourceSystemConnectionRead(_RedactedConnectionModel):
    model_config = ConfigDict(
        from_attributes=True, extra="forbid", hide_input_in_errors=True
    )

    @field_validator("connection_options_json", mode="before")
    @classmethod
    def read_options(
        cls, value: object, info: ValidationInfo
    ) -> (
        UnityCatalogConnectionOptions
        | DuckDBQuackConnectionOptions
        | OracleConnectionOptions
        | SQLServerConnectionOptions
        | ODBCConnectionOptions
        | PostgreSQLConnectionOptions
        | MongoDBConnectionOptions
        | MySQLConnectionOptions
        | None
        | SodaConnectionOptions
    ):
        # Preserve stored MySQL options and select the explicit REST contract for Unity Catalog.
        if value is None:
            return None
        model = connection_options_model(str(info.data.get("connector_type")))
        if isinstance(value, BaseModel):
            value = value.model_dump(exclude_unset=True)
        if (
            model is SodaConnectionOptions
            and isinstance(value, dict)
            and "target_source_system_id" in value
        ):
            # Retired mappings are unconfigured; retain independent business-rule settings.
            value = (
                {"business_rule_mapping": value["business_rule_mapping"]}
                if value.get("business_rule_mapping")
                else None
            )
            if value is None:
                return None
        return model.model_validate(value)

    id: int
    source_system_id: int
    connector_type: str
    host: str
    port: int
    database_name: str | None
    username: str
    credentials_configured: bool
    connection_options_json: (
        UnityCatalogConnectionOptions
        | DuckDBQuackConnectionOptions
        | OracleConnectionOptions
        | SQLServerConnectionOptions
        | ODBCConnectionOptions
        | PostgreSQLConnectionOptions
        | MongoDBConnectionOptions
        | MySQLConnectionOptions
        | SodaConnectionOptions
        | None
    )
    ssl_mode: str | None
    is_enabled: bool
    credential_version: int
    last_connection_test_at: datetime | None
    last_connection_test_status: str | None
    # Only sanitized diagnostics may be persisted by the connection tester.
    last_connection_test_message: str | None
    created_at: datetime
    updated_at: datetime


class SourceSystemPasswordReplace(_RedactedConnectionModel):
    model_config = ConfigDict(extra="forbid", hide_input_in_errors=True)

    password: Password = Field(
        exclude=True,
        repr=False,
        description="New write-only connection password.",
        json_schema_extra={"writeOnly": True},
    )


def _require_timezone(value: str) -> str:
    try:
        ZoneInfo(value)
    except (ZoneInfoNotFoundError, ValueError):
        raise ValueError("must be a valid IANA timezone") from None
    return value


Timezone = Annotated[
    str,
    StringConstraints(min_length=1, max_length=100),
    AfterValidator(_require_timezone),
]
IntervalMinutes = Annotated[int, Field(gt=0, le=2**31 - 1)]
CronExpression = Annotated[
    str,
    StringConstraints(strip_whitespace=True, min_length=1, max_length=255),
    AfterValidator(validate_cron),
]


def _require_schedule(
    is_enabled: bool | None,
    interval_minutes: int | None,
    cron_expression: str | None,
) -> None:
    count = int(interval_minutes is not None) + int(cron_expression is not None)
    if count > 1:
        raise ValueError(
            "Configure either interval_minutes or cron_expression, not both"
        )
    if is_enabled and count != 1:
        raise ValueError("An enabled schedule requires exactly one schedule expression")


class SourceSystemSyncScheduleCreate(BaseModel):
    model_config = ConfigDict(
        from_attributes=True,
        extra="forbid",
        json_schema_extra={
            "examples": [
                {"is_enabled": True, "interval_minutes": 60, "timezone": "UTC"},
            ]
        },
    )

    is_enabled: bool = False
    interval_minutes: IntervalMinutes | None = None
    cron_expression: CronExpression | None = None
    timezone: Timezone = "UTC"

    @model_validator(mode="after")
    def require_schedule(self) -> Self:
        _require_schedule(self.is_enabled, self.interval_minutes, self.cron_expression)
        return self


class SourceSystemSyncScheduleUpdate(BaseModel):
    """Validate partial changes against the stored schedule with resolve()."""

    model_config = ConfigDict(extra="forbid")

    is_enabled: bool | None = None
    interval_minutes: IntervalMinutes | None = None
    cron_expression: CronExpression | None = None
    timezone: Timezone | None = None

    @model_validator(mode="after")
    def require_valid_patch(self) -> Self:
        for field in ("is_enabled", "timezone"):
            if field in self.model_fields_set and getattr(self, field) is None:
                raise ValueError(f"{field} cannot be null")
        if self.interval_minutes is not None and self.cron_expression is not None:
            _require_schedule(False, self.interval_minutes, self.cron_expression)
        return self

    def resolve(
        self, current: SourceSystemSyncScheduleCreate
    ) -> SourceSystemSyncScheduleCreate:
        return SourceSystemSyncScheduleCreate.model_validate(
            {**current.model_dump(), **self.model_dump(exclude_unset=True)}
        )


class SourceSystemSyncScheduleRead(SourceSystemSyncScheduleCreate):
    id: int
    source_system_id: int
    next_run_at: datetime | None
    last_enqueued_at: datetime | None
    created_at: datetime
    updated_at: datetime


class SourceSystemSyncRunRead(BaseModel):
    # Submission-only feedback is absent from ordinary historical reads.
    submission_id: int | None = None
    submission_outcome: Literal["created", "coalesced", "replayed"] | None = None
    submission_message: str | None = None

    lineage_snapshot: SourceLineageSettings | None = None
    lineage_result: LineageOutcome | None = None
    runtime_lineage_result: RuntimeLineageOutcome | None = None
    sql_warehouse_result: SqlWarehouseOutcome | None = None
    # Source administrators can inspect the exact non-secret delegation configuration of a run.
    mapping_snapshot: dict[str, JsonValue] | None = None
    model_config = ConfigDict(from_attributes=True, extra="forbid")

    id: int
    source_system_id: int
    trigger_type: SourceSystemSyncTriggerType
    status: SourceSystemSyncStatus
    # Every job exposes its pinned scope snapshot and separate domain/scope counters.
    scan_policy_id: int | None = None
    job_kind: str = "sync"
    quality_metrics_json: dict[str, int] | None = None
    diagnostics_json: list[dict[str, JsonValue]] | None = None
    inventory_complete: bool | None = None
    containers_discovered: int = 0
    containers_excluded: int = 0
    domain_conflicts: int = 0
    domain_changes: int = 0
    scope_json: dict[str, JsonValue] | None
    started_at: datetime | None
    completed_at: datetime | None
    heartbeat_at: datetime | None
    assets_discovered: int
    assets_created: int
    assets_updated: int
    assets_unchanged: int
    relationships_created: int
    attributes_updated: int
    assets_marked_missing: int
    databases_discovered: int
    schemas_discovered: int
    collections_discovered: int = 0
    fields_discovered: int = 0
    tables_discovered: int
    views_discovered: int
    columns_discovered: int
    error_code: str | None
    error_message: str | None
    created_at: datetime
    updated_at: datetime


class SourceSystemSyncRunPageResponse(BaseModel):
    items: list[SourceSystemSyncRunRead]
    total: int


PublicSourceScanStatus = Literal[
    "succeeded", "partially_succeeded", "failed", "cancelled"
]


class PublicSourceScanRead(BaseModel):
    """Completed catalogue scan evidence available to public readers."""

    model_config = ConfigDict(from_attributes=True)

    id: int
    status: PublicSourceScanStatus
    created_at: datetime
    started_at: datetime | None
    completed_at: datetime | None
    schemas_discovered: int
    tables_discovered: int
    columns_discovered: int
    collections_discovered: int
    fields_discovered: int
    assets_created: int
    assets_updated: int
    assets_marked_missing: int
    quality_metrics_json: dict[str, int] | None = None


class PublicSourceScanPageResponse(BaseModel):
    items: list[PublicSourceScanRead]
    total: int


class SourceOverviewScan(BaseModel):
    """Catalogue readers see scan outcomes without protected configuration snapshots."""

    model_config = ConfigDict(from_attributes=True)
    id: int
    status: SourceSystemSyncStatus
    created_at: datetime
    started_at: datetime | None
    completed_at: datetime | None
    assets_created: int
    assets_updated: int
    assets_marked_missing: int
    quality_metrics_json: dict[str, int] | None = None


class SourceSystemOverviewRead(BaseModel):
    """Period totals cover completed source scans; chart samples are bounded."""

    days: int
    period_started_at: datetime
    as_of: datetime
    scans_total: int
    scans_succeeded: int
    scans_partial: int
    assets_created: int
    quality_check_count: int | None = None
    quality_metrics_json: dict[str, int] | None = None
    chart_scans: list[SourceOverviewScan]
    recent_scans: list[SourceOverviewScan]
    latest_completed_scan: SourceOverviewScan | None
    last_successful_scan: SourceOverviewScan | None


class TechnicalAssetCounts(BaseModel):
    # Catalogs are independently browsable roots for Unity Catalog.
    catalog: int = 0
    database: int = 0
    schema_count: int = Field(
        default=0, serialization_alias="schema", validation_alias="schema"
    )
    collection: int = 0
    field: int = 0
    table: int = 0
    view: int = 0
    column: int = 0
    # Volume inventory includes the storage container and its separately discovered contents.
    volume: int = 0
    directory: int = 0
    file: int = 0


class SourceRelationshipCountRead(BaseModel):
    # Unknown is distinct from zero; counts are exact at this request's MVCC snapshot and are never cached globally.
    count: int | None
    status: Literal["available", "unavailable"]


class SourceSystemDetailRead(SourceSystemRead):
    connector_configuration: ConnectorConfiguration | None = None
    connection_configured: bool
    credentials_configured: bool
    connection_health: Literal["not_configured", "untested", "succeeded", "failed"]
    last_connection_test_at: datetime | None
    sync_status: SourceSystemSyncStatus | None
    latest_sync_run: SourceSystemSyncRunRead | None
    # The latest request may be cancelled while an older execution still owns this Source.
    active_sync_run: SourceSystemSyncRunRead | None = None
    last_successful_sync_at: datetime | None
    next_scheduled_sync_at: datetime | None
    asset_counts: TechnicalAssetCounts
    relationship_count: int | None


class PublicSourceSystemDetailRead(SourceSystemCatalogueRead):
    """Catalogue inventory with completed scan evidence."""

    connector_configuration: ConnectorConfiguration | None = None
    sync_status: PublicSourceScanStatus | None
    latest_sync_run: PublicSourceScanRead | None
    last_successful_sync_at: datetime | None
    asset_counts: TechnicalAssetCounts
    relationship_count: int | None


class SourceSystemManagementOptions(BaseModel):
    # Source editors distinguish administrator freedom from required owner-branch assignment.
    can_create: bool
    allow_no_application_domain: bool
    application_domains: list[ApplicationDomainReference]


class ScanSubmissionRead(BaseModel):
    """Authorized attribution without retry keys, authorization digests or credentials."""

    model_config = ConfigDict(from_attributes=True)
    id: int
    run_id: int
    origin: SourceSystemSyncTriggerType
    requested_by_id: int | None
    application_id: int | None
    created_at: datetime
    coalesced: bool


class ScanSubmissionPage(BaseModel):
    # A keyset cursor keeps attribution reads bounded regardless of the number of duplicate submissions.
    items: list[ScanSubmissionRead]
    next_after_id: int | None
