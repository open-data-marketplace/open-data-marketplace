"""Temporary normalized discovery DTOs; these are not persistence models."""

from datetime import datetime
from typing import Annotated, Literal

from pydantic import (
    BaseModel,
    ConfigDict,
    Field,
    JsonValue,
    StringConstraints,
    field_validator,
    model_validator,
)

from app.connectors.errors import ConnectorErrorCode
from app.connectors.metadata_limits import (
    MAX_DISCOVERY_BATCH_BYTES,
    MetadataLimitError,
    metadata_bytes,
)

ConnectorType = Annotated[
    str,
    StringConstraints(
        min_length=1,
        max_length=100,
        pattern=r"^[a-z][a-z0-9_]*$",
        strip_whitespace=True,
    ),
]
AssetTypeCode = ConnectorType
RelationshipTypeCode = ConnectorType
ExternalIdentity = Annotated[str, StringConstraints(min_length=1, max_length=700)]
ObjectName = Annotated[str, StringConstraints(min_length=1, max_length=255)]


class _DiscoveryModel(BaseModel):
    model_config = ConfigDict(
        frozen=True, extra="forbid", strict=True, hide_input_in_errors=True
    )


class ConnectorCapabilities(_DiscoveryModel):
    supports_collections: bool = False
    supports_fields: bool = False
    supports_connection_test: bool
    supports_catalogs: bool
    supports_schemas: bool
    supports_tables: bool
    supports_views: bool
    supports_columns: bool
    supports_primary_keys: bool
    supports_foreign_keys: bool
    supports_indexes: bool
    supports_comments: bool
    supports_row_count: bool
    supports_incremental_scan: bool


class ConnectionMetadataSample(_DiscoveryModel):
    # Each result describes a single object kind within the requested sample.
    kind: Literal["table", "view"]
    status: Literal["verified", "limited", "unavailable", "access_denied"]
    missing_fields: tuple[str, ...] = ()


class ConnectionWarehouse(_DiscoveryModel):
    # Setup needs a warehouse identity and display metadata, not its connection details.
    id: Annotated[str, StringConstraints(pattern=r"^[A-Za-z0-9][A-Za-z0-9_-]{0,127}$")]
    name: Annotated[str, StringConstraints(min_length=1, max_length=100)]
    state: Annotated[str, StringConstraints(pattern=r"^[A-Z_]{1,32}$")] | None = None


class ConnectionTestResult(_DiscoveryModel):
    # Visibility and samples are transient setup evidence and never certify scan authority.
    warehouses: tuple[ConnectionWarehouse, ...] | None = None
    selected_warehouse_id: str | None = None
    catalogs_visible: bool | None = None
    metadata_samples: tuple[ConnectionMetadataSample, ...] = ()
    success: bool
    checked_at: datetime
    server_version: str | None = None
    latency_ms: Annotated[float, Field(ge=0)] | None = None
    sanitized_message: str | None = None
    error_code: ConnectorErrorCode | None = None


class DiscoveredAsset(_DiscoveryModel):
    asset_type_code: AssetTypeCode
    external_id: (
        Annotated[str, StringConstraints(min_length=1, max_length=255)] | None
    ) = None
    external_qualified_name: ExternalIdentity
    name: ObjectName
    display_name: ObjectName | None = None
    description: str | None = None
    external_url: str | None = None
    attributes: dict[str, JsonValue] = Field(default_factory=dict)
    metadata_json: dict[str, JsonValue] | None = None
    parent_external_qualified_name: ExternalIdentity | None = None
    parent_relationship_type_code: RelationshipTypeCode = "contains"

    @model_validator(mode="before")
    @classmethod
    def bounded_provider_record(cls, value: object) -> object:
        # Reject oversized or deeply nested provider values before field validation copies their mappings.
        if isinstance(value, dict):
            metadata_bytes(value)
        return value

    @field_validator("attributes", "metadata_json", mode="before")
    @classmethod
    def copy_json_mappings(cls, value: object) -> object:
        if isinstance(value, dict):
            return dict(value)
        return value


class DiscoveredRelationship(_DiscoveryModel):
    relationship_type_code: RelationshipTypeCode
    source_external_qualified_name: ExternalIdentity
    target_external_qualified_name: ExternalIdentity
    metadata_json: dict[str, JsonValue] | None = None

    @model_validator(mode="before")
    @classmethod
    def bounded_provider_record(cls, value: object) -> object:
        # Relationship evidence has the same storage and serialization exposure as an Asset's metadata.
        if isinstance(value, dict):
            metadata_bytes(value)
        return value

    @field_validator("metadata_json", mode="before")
    @classmethod
    def copy_metadata(cls, value: object) -> object:
        if isinstance(value, dict):
            return dict(value)
        return value


class DiscoveryScope(_DiscoveryModel):
    catalogs: tuple[ObjectName, ...] | None = None
    databases: tuple[ObjectName, ...] | None = None
    schemas: tuple[ObjectName, ...] | None = None
    include_collections: bool = True
    include_fields: bool = True
    include_tables: bool = True
    include_views: bool = True
    include_columns: bool = True
    include_relationships: bool = True
    include_indexes: bool = True

    @field_validator("catalogs", "databases", "schemas", mode="before")
    @classmethod
    def normalize_names(cls, value: object) -> object:
        if value is None:
            return None
        if isinstance(value, list | tuple):
            return tuple(value)
        return value

    @model_validator(mode="after")
    def require_unique_scope_names(self) -> "DiscoveryScope":
        for name, values in (
            ("catalogs", self.catalogs),
            ("databases", self.databases),
            ("schemas", self.schemas),
        ):
            if values is not None and len(values) != len(set(values)):
                raise ValueError(f"{name} must not contain duplicate names")
        return self


class DiscoveryEnumeration(_DiscoveryModel):
    """Evidence that a particular container's requested child population was enumerated."""

    container_identity: ExternalIdentity | None = None
    asset_type_codes: tuple[AssetTypeCode, ...] = ()
    status: Literal[
        "complete",
        "limited",
        "incomplete",
        "forbidden",
        "unavailable",
        "failed",
        "cancelled",
        "excluded",
        "not_requested",
    ]
    diagnostic: (
        Literal[
            "permission_denied",
            "source_unavailable",
            "invalid_metadata",
            "enumeration_failed",
            "discovery_cancelled",
            "column_metadata_unavailable",
            "unsupported_object_type",
            "ambiguous_identity",
            "granted_objects_only",
            "browse_only_visibility",
            "visibility_unverified",
        ]
        | ConnectorErrorCode
        | None
    ) = None

    @field_validator("asset_type_codes", mode="before")
    @classmethod
    def stored_codes(cls, value: object) -> object:
        # JSON scan snapshots store sequences as lists; restore the immutable connector contract on read.
        return tuple(value) if isinstance(value, list) else value

    def covers(self, name: str, kind: str) -> bool:
        # Only completed, exact container boundaries authorize missing detection for their children.
        return (
            self.status == "complete"
            and kind in self.asset_type_codes
            and self.container_identity is not None
            and name.startswith(self.container_identity + "/")
            and (
                kind in {"table", "view", "column"}
                or "/" not in name[len(self.container_identity) + 1 :]
            )
        )


def complete_column_population(
    qualified_name: str, enumerations: list[DiscoveryEnumeration]
) -> bool:
    # A specific table population overrides a broader namespace result, including explicit failures.
    applicable = [
        item
        for item in enumerations
        if "column" in item.asset_type_codes
        and item.container_identity is not None
        and (
            qualified_name == item.container_identity
            or qualified_name.startswith(item.container_identity + "/")
        )
    ]
    if not applicable:
        return False
    depth = max(len(item.container_identity or "") for item in applicable)
    return all(
        item.status == "complete"
        for item in applicable
        if len(item.container_identity or "") == depth
    )


class ScanWorkProgress(_DiscoveryModel):
    # Display work counts are independent of Asset import and reconciliation.
    unit: Literal[
        "tables", "views", "relations", "collections", "datasets", "observations"
    ]
    total: Annotated[int, Field(ge=0)]
    completed: Annotated[int, Field(ge=0)]


def relation_work(
    scope: DiscoveryScope, *, tables: int, views: int
) -> ScanWorkProgress:
    # Use the same table and view selection as the metadata scan.
    return ScanWorkProgress(
        unit="relations"
        if scope.include_tables and scope.include_views
        else "views"
        if scope.include_views
        else "tables",
        completed=0,
        total=(tables if scope.include_tables else 0)
        + (views if scope.include_views else 0),
    )


class DiscoveryBatch(_DiscoveryModel):
    # Connectors publish the inventory size before processing its metadata.
    work: ScanWorkProgress | None = None
    enumerations: tuple[DiscoveryEnumeration, ...] = ()
    assets: tuple[DiscoveredAsset, ...] = ()
    relationships: tuple[DiscoveredRelationship, ...] = ()
    warnings: tuple[str, ...] = ()
    is_complete: bool

    @model_validator(mode="after")
    def bounded_provider_batch(self) -> "DiscoveryBatch":
        # Row-count limits alone cannot bound the combined cost of many individually valid metadata records.
        total = metadata_bytes(
            self.model_dump(mode="json", exclude={"assets", "relationships"}),
            MAX_DISCOVERY_BATCH_BYTES,
        )
        for records in (self.assets, self.relationships):
            for record in records:
                total += metadata_bytes(record.model_dump(mode="json")) + 1
                if total > MAX_DISCOVERY_BATCH_BYTES:
                    raise MetadataLimitError()
        return self

    @field_validator(
        "assets", "relationships", "warnings", "enumerations", mode="before"
    )
    @classmethod
    def normalize_sequences(cls, value: object) -> object:
        if isinstance(value, list):
            return tuple(value)
        return value


class DiscoveryResult(_DiscoveryModel):
    connector_type: ConnectorType
    started_at: datetime
    completed_at: datetime
    assets_discovered: Annotated[int, Field(ge=0)]
    relationships_discovered: Annotated[int, Field(ge=0)] = 0
    databases_discovered: Annotated[int, Field(ge=0)] = 0
    schemas_discovered: Annotated[int, Field(ge=0)] = 0
    tables_discovered: Annotated[int, Field(ge=0)] = 0
    views_discovered: Annotated[int, Field(ge=0)] = 0
    columns_discovered: Annotated[int, Field(ge=0)] = 0
    warnings: tuple[str, ...] = ()
    complete: bool

    @field_validator("warnings", mode="before")
    @classmethod
    def normalize_warnings(cls, value: object) -> object:
        if isinstance(value, list):
            return tuple(value)
        return value

    @model_validator(mode="after")
    def require_ordered_timestamps(self) -> "DiscoveryResult":
        if self.completed_at < self.started_at:
            raise ValueError("completed_at must not precede started_at")
        return self


class ConnectorOptionChoice(BaseModel):
    # Select values are adapter-owned configuration, never credentials or role decisions.
    value: str
    label: str


class ConnectorAuthenticationMode(BaseModel):
    # Authentication choices declare their credential requirements for both API validation and rendering.
    code: str
    label: str
    credential_kind: Literal["username_password", "token", "none"]


class ConnectorOptionField(BaseModel):
    # UI hints describe safe configuration fields, never live credential values.
    key: str
    label: str
    kind: Literal["number", "schemas", "checkbox", "text", "names", "select"]
    default: str | int | bool | None = None
    minimum: int | None = None
    maximum: int | None = None
    help_text: str | None = None
    choices: list[ConnectorOptionChoice] = Field(default_factory=list)
    required_ssl_modes: list[str] = Field(default_factory=list)


class ConnectorConfiguration(BaseModel):
    # Business workflow is independent of whether a database calls its namespaces catalogs or schemas.
    code: str
    name: str
    source_types: list[str]
    source_type_choices: list[ConnectorOptionChoice] = Field(default_factory=list)
    default_port: int
    flow: Literal["catalog_mapping", "database", "configuration"]
    credential_kind: Literal["username_password", "token"] = "username_password"
    authentication_modes: list[ConnectorAuthenticationMode] = Field(
        default_factory=list
    )
    authentication_option: str | None = None
    default_authentication: str | None = None
    review_container_kind: Literal["catalog", "database", "schema"] | None = None
    scope_preview_supported: bool = False
    lineage_provider_selection: bool = True
    lineage_help_text: str | None = None
    credential_label: str | None = None
    protocol_label: str | None = None
    connection_description: str | None = None
    dataset_type: Literal["table", "collection"] = "table"
    field_type: Literal["column", "field"] = "column"
    database_required: bool = False
    database_label: str | None = None
    database_help: str | None = None
    discovery_notice: str | None = None
    container_kinds: list[Literal["catalog", "database", "schema"]] = Field(
        default_factory=lambda: ["database"]
    )
    ssl_modes: list[str] = Field(default_factory=list)
    ssl_mode_choices: list[ConnectorOptionChoice] = Field(default_factory=list)
    default_ssl_mode: str | None = None
    option_fields: list[ConnectorOptionField] = Field(default_factory=list)

    @model_validator(mode="after")
    def authentication_contract(self) -> "ConnectorConfiguration":
        # Existing adapters get an explicit single mode; new profiles cannot advertise ambiguous defaults.
        if not self.authentication_modes:
            self.authentication_modes = [
                ConnectorAuthenticationMode(
                    code=self.credential_kind,
                    label="Authentication token"
                    if self.credential_kind == "token"
                    else "Username and password",
                    credential_kind=self.credential_kind,
                )
            ]
        # One adapter may expose distinct setup variants without creating competing Source identities.
        variants = [choice.value for choice in self.source_type_choices]
        if len(variants) != len(set(variants)) or any(
            value not in self.source_types for value in variants
        ):
            raise ValueError("Source type choices must be unique registered aliases")
        keys = [field.key for field in self.option_fields]
        if len(keys) != len(set(keys)) or self.authentication_option in keys:
            raise ValueError("Connection option selectors must be unambiguous")
        for field in self.option_fields:
            if field.kind == "select":
                values = [choice.value for choice in field.choices]
                if (
                    not values
                    or len(values) != len(set(values))
                    or field.default not in values
                ):
                    raise ValueError(
                        "Select fields need unique choices and a valid default"
                    )
        codes = [mode.code for mode in self.authentication_modes]
        if len(codes) != len(set(codes)):
            raise ValueError("Authentication modes must be unique")
        if self.default_authentication is None:
            self.default_authentication = codes[0]
        if self.default_authentication not in codes or (
            len(codes) > 1 and not self.authentication_option
        ):
            raise ValueError("Authentication needs a valid default and selector option")
        return self

    def authentication_mode(
        self, options: dict[str, JsonValue]
    ) -> ConnectorAuthenticationMode | None:
        # Unknown authentication never waives credentials, including malformed retained configuration.
        code = (
            options.get(self.authentication_option, self.default_authentication)
            if self.authentication_option
            else self.default_authentication
        )
        return next(
            (mode for mode in self.authentication_modes if mode.code == code), None
        )
