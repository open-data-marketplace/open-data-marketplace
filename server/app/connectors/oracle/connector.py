"""Read-only Oracle dictionary discovery with normal authentication in Thin mode."""

from collections import defaultdict
from collections.abc import Callable, Iterator
from datetime import UTC, datetime
from time import perf_counter
from typing import TypedDict, cast

import oracledb
from pydantic import JsonValue, SecretStr

from app.connectors.base import MetadataConnector
from app.connectors.egress import (
    require_authenticated_source_tls,
    require_source_destination,
)
from app.connectors.errors import (
    ConnectorAuthenticationError,
    ConnectorCancelledError,
    ConnectorConfigurationError,
    ConnectorConnectionError,
    ConnectorError,
    ConnectorErrorCode,
    ConnectorPermissionError,
)
from app.connectors.lineage import LineageFile, LineageProvider
from app.connectors.models import (
    ConnectionTestResult,
    ConnectorCapabilities,
    DiscoveredAsset,
    DiscoveredRelationship,
    DiscoveryBatch,
    DiscoveryEnumeration,
    DiscoveryScope,
    relation_work,
)
from app.connectors.oracle import queries
from app.connectors.oracle.configuration import (
    OracleConnectionOptions,
    validate_service_address,
)
from app.connectors.oracle.mapping import external_id, qualified_name
from app.source_systems.schemas import SourceSystemConnectionRead

Row = dict[str, JsonValue]


class OracleServiceError(ConnectorConfigurationError):
    error_code: ConnectorErrorCode = "service_unavailable"
    user_message = "The Oracle listener does not recognize this service name; check the service/PDB, not a SID"


class OracleLockedError(ConnectorAuthenticationError):
    error_code: ConnectorErrorCode = "account_locked"
    user_message = "The Oracle account is locked; contact its database administrator"


class OracleExpiredError(ConnectorAuthenticationError):
    error_code: ConnectorErrorCode = "account_expired"
    user_message = "The Oracle account password has expired; update it with its database administrator"


class OracleUnsupportedError(ConnectorConfigurationError):
    error_code: ConnectorErrorCode = "unsupported_authentication"
    user_message = "This Oracle connector requires supported normal authentication in python-oracledb Thin mode"


class _Description(TypedDict, total=False):
    # Missing source comments cannot authorize clearing steward-maintained descriptions.
    description: str | None


def error_identity(error: oracledb.Error) -> tuple[int, str]:
    # Driver error codes are safe classification input; full messages may contain source addresses or SQL.
    current: BaseException | None = error
    identity = (0, "")
    # Thin-mode transport errors can wrap a specific listener error; inspect structured causes, never message text.
    for _ in range(5):
        if not isinstance(current, oracledb.Error):
            break
        detail = current.args[0] if current.args else None
        identity = (
            int(getattr(detail, "code", 0)),
            str(getattr(detail, "full_code", "")),
        )
        if identity[0] or identity[1] != "DPY-6005":
            break
        current = current.__cause__
    return identity


def source_error(error: oracledb.Error) -> ConnectorError:
    # Expected connection failures map to fixed help text without echoing Oracle's diagnostics.
    code, full_code = error_identity(error)
    if code in {12514, 12505} or full_code == "DPY-6001":
        return OracleServiceError()
    if code == 28000:
        return OracleLockedError()
    if code in {28001, 28002}:
        return OracleExpiredError()
    if code in {1017, 1005} or full_code == "DPY-4001":
        return ConnectorAuthenticationError()
    if code in {1031, 942, 1045}:
        return ConnectorPermissionError()
    if code in {28040, 12737} or full_code in {"DPY-3010", "DPY-3015", "DPY-3001"}:
        return OracleUnsupportedError()
    return ConnectorConnectionError()


def native_type(row: Row) -> str:
    # Oracle DATE includes time; retain native names instead of coercing it to a date-only type.
    name = str(row["data_type"])
    if row.get("data_type_owner"):
        return f"{row['data_type_owner']}.{name}"
    if name == "NUMBER":
        precision, scale = row.get("data_precision"), row.get("data_scale")
        if precision is None:
            return "NUMBER" if scale is None else f"NUMBER(*,{scale})"
        return (
            f"NUMBER({precision},{scale})"
            if scale is not None
            else f"NUMBER({precision})"
        )
    if name in {"VARCHAR2", "CHAR"}:
        char_semantics = row.get("char_used") == "C"
        length = row.get("char_length") if char_semantics else row.get("data_length")
        return f"{name}({length} {'CHAR' if char_semantics else 'BYTE'})"
    if name in {"NVARCHAR2", "NCHAR"}:
        return f"{name}({row.get('char_length')})"
    if name == "RAW":
        return f"RAW({row.get('data_length')})"
    if name == "FLOAT" and row.get("data_precision") is not None:
        return f"FLOAT({row['data_precision']})"
    # TIMESTAMP(n) and its time-zone variants already include precision in the dictionary name.
    return name


class OracleMetadataConnector(MetadataConnector):
    def lineage_provider(
        self, fixture: "LineageFile | None" = None
    ) -> "LineageProvider":
        # Optional lineage reads the connector's native dependency metadata through the shared persistence boundary.
        from app.connectors.oracle.lineage import provider

        return provider(self)

    def __init__(
        self,
        configuration: SourceSystemConnectionRead,
        password: SecretStr,
        *,
        source_system_code: str,
        batch_size: int = 500,
        connection_timeout: int = 10,
        is_cancelled: Callable[[], bool] | None = None,
    ) -> None:
        # The existing worker supplies secrets, safe-unit limits, policy gates and cancellation.
        require_source_destination(configuration.host, configuration.port)
        self.configuration = configuration
        self.options = OracleConnectionOptions.model_validate(
            configuration.connection_options_json.model_dump(exclude_unset=True)
            if configuration.connection_options_json
            else {}
        )
        require_authenticated_source_tls(verified=self.options.tls)
        self.password = password
        self.source = source_system_code
        self.batch_size = max(1, min(batch_size, 1000))
        self.timeout = min(connection_timeout, self.options.connect_timeout)
        self.cancelled = is_cancelled or (lambda: False)

    @property
    def connector_type(self) -> str:
        # One Oracle service/PDB is configured per source registration.
        return "oracle"

    @property
    def capabilities(self) -> ConnectorCapabilities:
        # Referential constraints and collected definitions never imply data-flow lineage.
        return ConnectorCapabilities(
            supports_connection_test=True,
            supports_catalogs=False,
            supports_schemas=True,
            supports_tables=True,
            supports_views=True,
            supports_columns=True,
            supports_primary_keys=True,
            supports_foreign_keys=True,
            supports_indexes=True,
            supports_comments=True,
            supports_row_count=False,
            supports_incremental_scan=False,
        )

    def _connect(self) -> oracledb.Connection:
        # Driver parameter objects separate credentials and service names from DSN syntax and administrative modes.
        if not oracledb.is_thin_mode():
            raise OracleUnsupportedError()
        try:
            validate_service_address(
                self.configuration.host, self.configuration.database_name or ""
            )
        except ValueError:
            raise ConnectorConfigurationError() from None
        params = oracledb.ConnectParams(
            host=self.configuration.host,
            port=self.configuration.port,
            service_name=self.configuration.database_name,
            tcp_connect_timeout=self.timeout,
            retry_count=0,
            protocol="tcps" if self.options.tls else "tcp",
            ssl_server_dn_match=True,
        )
        connection = oracledb.connect(
            user=self.configuration.username,
            password=self.password.get_secret_value(),
            params=params,
            mode=oracledb.AUTH_MODE_DEFAULT,
        )
        connection.call_timeout = self.options.call_timeout
        return connection

    def _check_cancelled(self) -> None:
        # Cancelled scopes never emit a completion certificate for unseen metadata.
        if self.cancelled():
            raise ConnectorCancelledError()

    def _clean(self, value: object) -> JsonValue:
        # Read dictionary LOB values while their cursor is alive, without logging definitions or credentials.
        if isinstance(value, oracledb.LOB):
            value = value.read()
        if value is None or isinstance(value, bool | int | float):
            return value
        if isinstance(value, dict):
            return {str(k): self._clean(v) for k, v in value.items()}
        if isinstance(value, list | tuple):
            return [self._clean(v) for v in value]
        text_value = str(value)
        secret = self.password.get_secret_value()
        return text_value.replace(secret, "[redacted]") if secret else text_value

    def _rows(
        self, connection: oracledb.Connection, query: str, params: dict[str, JsonValue]
    ) -> Iterator[Row]:
        # Only dictionary field aliases are normalized; original owner/object/column values retain case.
        with connection.cursor() as cursor:
            cursor.arraysize = self.batch_size
            cursor.execute(query, params)
            names = [
                cast(str, column[0]).lower() for column in cursor.description or []
            ]
            while rows := cursor.fetchmany(self.batch_size):
                self._check_cancelled()
                for row in rows:
                    yield {
                        name: self._clean(value)
                        for name, value in zip(names, row, strict=True)
                    }

    def test_connection(self) -> ConnectionTestResult:
        # Verify the exact configured service with Oracle's lightweight DUAL query.
        started = perf_counter()
        try:
            with self._connect() as connection:
                with connection.cursor() as cursor:
                    cursor.execute("SELECT 1 FROM dual")
                    result = cursor.fetchone()
                version = connection.version
            return ConnectionTestResult(
                success=bool(result and result[0] == 1),
                checked_at=datetime.now(UTC).replace(tzinfo=None),
                server_version=version,
                latency_ms=(perf_counter() - started) * 1000,
                sanitized_message="Oracle connection succeeded",
            )
        except oracledb.Error as error:
            raise source_error(error) from None

    def _asset(
        self,
        kind: str,
        service: str,
        row: Row,
        *parents: str,
        relation: Row | None = None,
        attributes: dict[str, JsonValue] | None = None,
        metadata: dict[str, JsonValue] | None = None,
    ) -> DiscoveredAsset:
        # OBJECT_ID plus creation generation prevents name reuse from transferring governance; columns add internal ID.
        identity = relation if relation is not None else row
        description: _Description = {}
        if row.get("description") is not None:
            description["description"] = str(row["description"])
        name = str(row["name"])
        return DiscoveredAsset(
            asset_type_code=kind,
            name=name,
            **description,
            external_id=external_id(
                service,
                "relation" if kind in {"table", "view", "column"} else kind,
                int(cast(int, identity["oid"])),
                str(identity.get("creation", "")),
                int(cast(int, row["internal_id"])) if kind == "column" else None,
            ),
            external_qualified_name=qualified_name(self.source, *parents, name),
            parent_external_qualified_name=qualified_name(self.source, *parents)
            if parents
            else None,
            attributes=attributes or {},
            metadata_json=metadata or {},
        )

    @staticmethod
    def _batch(
        assets: list[DiscoveredAsset],
        scope: DiscoveryScope,
        *,
        enumeration: DiscoveryEnumeration | None = None,
        warnings: tuple[str, ...] = (),
    ) -> DiscoveryBatch:
        # The shared worker owns persistence, domain attribution, audit, visibility and scan leases.
        return DiscoveryBatch(
            assets=tuple(assets),
            relationships=tuple(
                DiscoveredRelationship(
                    relationship_type_code="contains",
                    source_external_qualified_name=a.parent_external_qualified_name,
                    target_external_qualified_name=a.external_qualified_name,
                )
                for a in assets
                if scope.include_relationships
                and a.parent_external_qualified_name is not None
            ),
            enumerations=(enumeration,) if enumeration else (),
            warnings=warnings,
            is_complete=False,
        )

    def _optional(
        self,
        connection: oracledb.Connection,
        query: str,
        params: dict[str, JsonValue],
        warnings: list[str],
    ) -> list[Row]:
        # Optional metadata must not discard accessible relations or cause privilege expansion.
        try:
            return list(self._rows(connection, query, params))
        except oracledb.Error as error:
            if error_identity(error)[0] not in {942, 1031}:
                raise
            warnings.append("optional_metadata_unavailable")
            return []

    def discover(self, scope: DiscoveryScope) -> Iterator[DiscoveryBatch]:
        # ALL_* views expose granted objects, never an authoritative database-wide inventory.
        observed: set[str] = set()
        edges: dict[tuple[str, str], list[JsonValue]] = defaultdict(list)
        service = self.configuration.database_name
        if (
            not service
            or scope.databases is not None
            and service not in scope.databases
        ):
            raise ConnectorConfigurationError()
        try:
            with self._connect() as connection:
                context = next(self._rows(connection, queries.CONTEXT, {}))
                root = self._asset(
                    "database",
                    service,
                    {"name": service, "oid": 0},
                    metadata={
                        **context,
                        "metadata_visibility": "accessible_objects_only",
                    },
                )
                yield self._batch([root], scope)
                if not self.container_allowed(root):
                    yield DiscoveryBatch(is_complete=True)
                    return
                selected = set(self.options.schemas or [])
                requested = set(scope.schemas or [])
                owners = list(self._rows(connection, queries.OWNERS, {}))
                if (selected | requested) - {str(row["name"]) for row in owners}:
                    yield DiscoveryBatch(
                        warnings=("owner_unavailable_or_oracle_maintained",),
                        is_complete=False,
                    )
                # Retain policy decisions so the work count never probes excluded owners.
                owner_plan = []
                for owner in owners:
                    self._check_cancelled()
                    name = str(owner["name"])
                    if (selected and name not in selected) or (
                        scope.schemas is not None and name not in requested
                    ):
                        continue
                    owner_asset = self._asset(
                        "schema",
                        service,
                        owner,
                        service,
                        metadata={"metadata_visibility": "accessible_objects_only"},
                    )
                    owner_plan.append(
                        (owner, owner_asset, self.container_allowed(owner_asset))
                    )
                if self.report_work and (scope.include_tables or scope.include_views):
                    tables = views = 0
                    try:
                        for owner, _, allowed in owner_plan:
                            if not allowed:
                                continue
                            self._check_cancelled()
                            for row in self._rows(
                                connection,
                                queries.RELATION_COUNTS,
                                {"owner": owner["name"]},
                            ):
                                if row["kind"] in {"VIEW", "MATERIALIZED VIEW"}:
                                    views += int(cast(int, row["total"]))
                                else:
                                    tables += int(cast(int, row["total"]))
                    except oracledb.Error:
                        # A count failure leaves discovery and its existing diagnostics in charge.
                        pass
                    else:
                        yield DiscoveryBatch(
                            work=relation_work(scope, tables=tables, views=views),
                            is_complete=False,
                        )
                for owner, owner_asset, allowed in owner_plan:
                    self._check_cancelled()
                    name = str(owner["name"])
                    if not allowed:
                        yield self._batch([owner_asset], scope)
                        continue
                    # Check visibility only after the pinned policy has permitted child enumeration.
                    if not selected and scope.schemas is None:
                        visible = next(
                            self._rows(connection, queries.RELATIONS, {"owner": name}),
                            None,
                        )
                        if visible is None:
                            continue
                    yield self._batch([owner_asset], scope)
                    try:
                        yield from self._owner(
                            connection,
                            service,
                            owner,
                            owner_asset,
                            scope,
                            observed,
                            edges,
                        )
                    except oracledb.Error as error:
                        if not isinstance(
                            source_error(error), ConnectorPermissionError
                        ):
                            raise
                        yield self._batch(
                            [],
                            scope,
                            enumeration=DiscoveryEnumeration(
                                container_identity=owner_asset.external_qualified_name,
                                asset_type_codes=("table", "view", "column"),
                                status="forbidden",
                                diagnostic="permission_denied",
                            ),
                            warnings=("permission_denied",),
                        )
                relationships = [
                    DiscoveredRelationship(
                        relationship_type_code="foreign_key",
                        source_external_qualified_name=source,
                        target_external_qualified_name=target,
                        metadata_json={"foreign_keys": keys},
                    )
                    for (source, target), keys in edges.items()
                    if scope.include_relationships
                    and source in observed
                    and target in observed
                ]
                for offset in range(0, len(relationships), self.batch_size):
                    self._check_cancelled()
                    yield DiscoveryBatch(
                        relationships=tuple(
                            relationships[offset : offset + self.batch_size]
                        ),
                        is_complete=False,
                    )
        except oracledb.Error as error:
            raise source_error(error) from None
        self._check_cancelled()
        yield DiscoveryBatch(is_complete=True)

    def _owner(
        self,
        connection: oracledb.Connection,
        service: str,
        owner: Row,
        owner_asset: DiscoveredAsset,
        scope: DiscoveryScope,
        observed: set[str],
        edges: dict[tuple[str, str], list[JsonValue]],
    ) -> Iterator[DiscoveryBatch]:
        # Owner coverage deliberately remains uncertified: a missing grant must not imply deletion.
        params: dict[str, JsonValue] = {"owner": owner["name"]}
        for relation in self._rows(connection, queries.RELATIONS, params):
            self._check_cancelled()
            is_view = relation["kind"] in {"VIEW", "MATERIALIZED VIEW"}
            if (is_view and not scope.include_views) or (
                not is_view and not scope.include_tables
            ):
                continue
            bound = {**params, "name": relation["name"]}
            columns = list(self._rows(connection, queries.COLUMNS, bound))
            current = next(
                self._rows(
                    connection, queries.CURRENT, {**bound, "kind": relation["kind"]}
                ),
                None,
            )
            if (
                not columns
                or current is None
                or current["oid"] != relation["oid"]
                or current["creation"] != relation["creation"]
            ):
                yield self._batch(
                    [], scope, warnings=("relation_metadata_unavailable",)
                )
                continue
            warnings: list[str] = []
            identity_columns = {
                str(row["column_name"]): row
                for row in self._optional(
                    connection, queries.IDENTITIES, bound, warnings
                )
            }
            keys: dict[tuple[str, str], dict[str, JsonValue]] = {}
            for row in self._rows(connection, queries.CONSTRAINTS, bound):
                key = keys.setdefault(
                    (str(row["owner"]), str(row["constraint_name"])),
                    {
                        "name": row["constraint_name"],
                        "owner": row["owner"],
                        "kind": row["constraint_type"],
                        "status": row["status"],
                        "validated": row["validated"],
                        "deferrable": row["deferrable"],
                        "deferred": row["deferred"],
                        "target_owner": row["target_owner"],
                        "target_table": row["target_table"],
                        "delete_rule": row["delete_rule"],
                        "columns": [],
                        "column_mappings": [],
                    },
                )
                if row["column_name"] is not None:
                    cast(list[JsonValue], key["columns"]).append(row["column_name"])
                    if row["constraint_type"] == "R":
                        cast(list[JsonValue], key["column_mappings"]).append(
                            {
                                "source_column": row["column_name"],
                                "target_column": row["target_column"],
                                "ordinal_position": row["position"],
                            }
                        )
            indexes: dict[tuple[str, str], dict[str, JsonValue]] = {}
            if scope.include_indexes:
                for row in self._optional(connection, queries.INDEXES, bound, warnings):
                    index = indexes.setdefault(
                        (str(row["owner"]), str(row["index_name"])),
                        {
                            "owner": row["owner"],
                            "name": row["index_name"],
                            "type": row["index_type"],
                            "unique": row["uniqueness"] == "UNIQUE",
                            "status": row["status"],
                            "columns": [],
                        },
                    )
                    cast(list[JsonValue], index["columns"]).append(
                        {
                            "name": row["column_name"],
                            "ordinal_position": row["column_position"],
                            "descending": row["descend"] == "DESC",
                        }
                    )
            metadata: dict[str, JsonValue] = {
                "provider_type": relation["kind"],
                "provider_created_at": relation["creation"],
                "primary_key": next(
                    (key for key in keys.values() if key["kind"] == "P"), None
                ),
                "unique_constraints": [
                    key for key in keys.values() if key["kind"] == "U"
                ],
                "foreign_keys": [key for key in keys.values() if key["kind"] == "R"],
                "metadata_visibility": "accessible_objects_only",
            }
            if scope.include_indexes:
                metadata["indexes"] = list(indexes.values())
            identity = qualified_name(
                self.source, service, str(owner["name"]), str(relation["name"])
            )
            for key in keys.values():
                if key["kind"] == "R" and key["target_owner"] and key["target_table"]:
                    target = qualified_name(
                        self.source,
                        service,
                        str(key["target_owner"]),
                        str(key["target_table"]),
                    )
                    edges[(identity, target)].append(key)
            if is_view and self.options.include_view_definitions:
                query = (
                    queries.MVIEW_DEFINITION
                    if relation["kind"] == "MATERIALIZED VIEW"
                    else queries.VIEW_DEFINITION
                )
                definition = self._optional(connection, query, bound, warnings)
                if definition and definition[0]["definition"] is not None:
                    metadata["view_definition"] = definition[0]["definition"]
                else:
                    warnings.append("view_definition_unavailable")
            yield self._batch(
                [
                    self._asset(
                        "view" if is_view else "table",
                        service,
                        relation,
                        service,
                        str(owner["name"]),
                        metadata=metadata,
                        attributes={
                            "view_type": "materialized"
                            if relation["kind"] == "MATERIALIZED VIEW"
                            else "standard"
                        }
                        if is_view
                        else {"table_type": "BASE TABLE"},
                    )
                ],
                scope,
                warnings=tuple(set(warnings)),
            )
            observed.add(identity)
            if scope.include_columns:
                for offset in range(0, len(columns), self.batch_size):
                    assets = [
                        self._asset(
                            "column",
                            service,
                            column,
                            service,
                            str(owner["name"]),
                            str(relation["name"]),
                            relation=relation,
                            attributes={
                                "data_type": str(column["data_type"]),
                                "native_type": native_type(column),
                                "nullable": column["nullable"] == "Y",
                            },
                            metadata={
                                **column,
                                "identity": identity_columns.get(str(column["name"])),
                                "is_virtual": column["virtual_column"] == "YES",
                            },
                        )
                        for column in columns[offset : offset + self.batch_size]
                    ]
                    yield self._batch(assets, scope)
                yield self._batch(
                    [],
                    scope,
                    enumeration=DiscoveryEnumeration(
                        container_identity=identity,
                        asset_type_codes=("column",),
                        status="complete",
                    ),
                )
        yield self._batch(
            [],
            scope,
            enumeration=DiscoveryEnumeration(
                container_identity=owner_asset.external_qualified_name,
                asset_type_codes=("table", "view"),
                status="limited",
                diagnostic="granted_objects_only",
            ),
        )
