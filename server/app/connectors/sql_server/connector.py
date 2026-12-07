"""Read-only database metadata through SQLAlchemy's SQL Server / pyodbc dialect."""

from collections import defaultdict
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from datetime import UTC, datetime
from time import perf_counter
from typing import TypedDict, cast

import pyodbc
from pydantic import JsonValue, SecretStr
from sqlalchemy import URL, Connection, Engine, bindparam, create_engine, text
from sqlalchemy.exc import DBAPIError
from sqlalchemy.pool import NullPool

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
from app.connectors.sql_server import queries
from app.connectors.sql_server.configuration import DRIVER, SQLServerConnectionOptions
from app.connectors.sql_server.mapping import external_id, qualified_name
from app.source_systems.schemas import SourceSystemConnectionRead

Row = dict[str, object]


class SQLServerDriverError(ConnectorConfigurationError):
    # A missing operating-system driver needs operator action, not another password attempt.
    error_code: ConnectorErrorCode = "driver_unavailable"
    user_message = "Install Microsoft ODBC Driver 18 for SQL Server on the backend host"


class SQLServerDatabaseError(ConnectorConfigurationError):
    error_code: ConnectorErrorCode = "database_not_found"
    user_message = "The configured SQL Server database is missing or inaccessible"


class SQLServerCertificateError(ConnectorConnectionError):
    error_code: ConnectorErrorCode = "certificate_validation_failed"
    user_message = "Server certificate validation failed; configure a trusted certificate or explicitly trust a local self-signed server"


class _Description(TypedDict, total=False):
    # Absent extended properties do not authorize clearing a steward's description.
    description: str | None


def source_error(error: DBAPIError | pyodbc.Error) -> ConnectorError:
    # Only classify driver diagnostics locally. Neither raw text nor connection strings leave this boundary.
    original = error.orig if isinstance(error, DBAPIError) else error
    values = tuple(str(arg) for arg in getattr(original, "args", ()))
    state = values[0] if values else ""
    message = " ".join(values).lower()
    if state in {"IM002", "IM003", "01000"} and (
        "driver" in message or "lib" in message
    ):
        return SQLServerDriverError()
    if "certificate" in message or "ssl provider" in message:
        return SQLServerCertificateError()
    if "4060" in message or "cannot open database" in message:
        return SQLServerDatabaseError()
    if state == "28000" or "18456" in message:
        return ConnectorAuthenticationError()
    if "229" in message or "permission" in message or state == "42501":
        return ConnectorPermissionError()
    return ConnectorConnectionError()


def native_type(row: Row) -> str:
    # Unicode catalog lengths are bytes; MAX and precision belong to the physical source type.
    name = str(row["data_type"])
    if row.get("is_user_defined"):
        return f"{row['type_schema']}.{name}"
    if name in {"varchar", "nvarchar", "char", "nchar", "binary", "varbinary"}:
        length = int(cast(int, row["max_length"]))
        size = (
            "max"
            if length == -1
            else str(length // 2 if name in {"nvarchar", "nchar"} else length)
        )
        return f"{name}({size})"
    if name in {"decimal", "numeric"}:
        return f"{name}({row['precision']},{row['scale']})"
    if name in {"time", "datetime2", "datetimeoffset"}:
        return f"{name}({row['scale']})"
    if name == "float":
        return f"float({row['precision']})"
    return name


class SQLServerMetadataConnector(MetadataConnector):
    def lineage_provider(
        self, fixture: "LineageFile | None" = None
    ) -> "LineageProvider":
        # Optional lineage reads the connector's native dependency metadata through the shared persistence boundary.
        from app.connectors.sql_server.lineage import provider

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
        # The adapter consumes the same encrypted-credential and cancellation contract as other sources.
        require_source_destination(configuration.host, configuration.port)
        self.configuration = configuration
        self.options = SQLServerConnectionOptions.model_validate(
            configuration.connection_options_json.model_dump(exclude_unset=True)
            if configuration.connection_options_json
            else {}
        )
        require_authenticated_source_tls(
            verified=self.options.encrypt and not self.options.trust_server_certificate
        )
        self.password = password
        self.source = source_system_code
        self.batch_size = max(1, min(batch_size, 1000))
        self.timeout = min(connection_timeout, self.options.connect_timeout)
        self.cancelled = is_cancelled or (lambda: False)

    @property
    def connector_type(self) -> str:
        # One adapter supports SQL Server and Azure SQL Database with SQL authentication.
        return "sql_server"

    @property
    def capabilities(self) -> ConnectorCapabilities:
        # Keys and view definitions are metadata; neither is evidence of data-flow lineage.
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

    def connection_url(self) -> URL:
        # SQLAlchemy escapes driver values, including semicolons and closing braces in passwords.
        return URL.create(
            "mssql+pyodbc",
            username=self.configuration.username,
            password=self.password.get_secret_value(),
            host=self.configuration.host,
            port=self.configuration.port,
            database=self.configuration.database_name,
            query={
                "driver": DRIVER,
                "Encrypt": "yes" if self.options.encrypt else "no",
                "TrustServerCertificate": "yes"
                if self.options.trust_server_certificate
                else "no",
                "MARS_Connection": "Yes",
                "ApplicationIntent": "ReadOnly",
            },
        )

    def _engine(self) -> Engine:
        # Python's pyodbc package does not install Microsoft's native ODBC driver.
        if DRIVER not in pyodbc.drivers():
            raise SQLServerDriverError()
        url = self.connection_url()
        args, _ = url.get_dialect()().create_connect_args(url)
        connection_string = str(args[0])

        def connect() -> pyodbc.Connection:
            # Apply the query deadline before dialect initialization as well as metadata queries.
            connection = pyodbc.connect(connection_string, timeout=self.timeout)
            connection.timeout = self.options.query_timeout
            return connection

        return create_engine(
            url, creator=connect, poolclass=NullPool, hide_parameters=True
        )

    @contextmanager
    def _connection(self) -> Iterator[Connection]:
        # A metadata scan never issues source writes, USE, or server-level database enumeration.
        engine = self._engine()
        try:
            with engine.connect() as connection:
                yield connection
        finally:
            engine.dispose()

    def _check_cancelled(self) -> None:
        # Interrupted queries cannot certify completeness or trigger destructive reconciliation.
        if self.cancelled():
            raise ConnectorCancelledError()

    def _safe(self, value: object) -> JsonValue:
        # Convert provider-only values to JSON while protecting the active password in source comments.
        if isinstance(value, str):
            secret = self.password.get_secret_value()
            return value.replace(secret, "[redacted]") if secret else value
        if value is None or isinstance(value, bool | int | float):
            return value
        if isinstance(value, list | tuple):
            return [self._safe(v) for v in value]
        if isinstance(value, dict):
            return {str(k): self._safe(v) for k, v in value.items()}
        return str(value)

    def test_connection(self) -> ConnectionTestResult:
        # Test only connectivity to the selected database, not access to business records.
        started = perf_counter()
        try:
            with self._connection() as connection:
                row = (
                    connection.execute(
                        text(
                            "SELECT 1 AS ok, CAST(SERVERPROPERTY('ProductVersion') AS varchar(50)) AS version"
                        )
                    )
                    .mappings()
                    .one()
                )
            return ConnectionTestResult(
                success=row["ok"] == 1,
                checked_at=datetime.now(UTC).replace(tzinfo=None),
                server_version=str(row["version"]),
                latency_ms=(perf_counter() - started) * 1000,
                sanitized_message="SQL Server connection succeeded",
            )
        except (DBAPIError, pyodbc.Error) as error:
            raise source_error(error) from None

    def _asset(
        self,
        kind: str,
        database: str,
        row: Row,
        *parents: str,
        relation: Row | None = None,
        attributes: dict[str, JsonValue] | None = None,
        metadata: dict[str, JsonValue] | None = None,
    ) -> DiscoveredAsset:
        # Creation time prevents a new object reusing an old object_id from inheriting governance.
        identity = relation if relation is not None else row
        creation = str(identity.get("create_date", ""))
        description: _Description = {}
        if row.get("description") is not None:
            description["description"] = str(self._safe(row["description"]))
        name = str(row["name"])
        return DiscoveredAsset(
            asset_type_code=kind,
            name=name,
            **description,
            external_id=external_id(
                database,
                "relation" if kind in {"table", "view", "column"} else kind,
                int(cast(int, identity["oid"])),
                creation,
                int(cast(int, row["position"])) if kind == "column" else None,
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
        # Persistence, audit, domain resolution and leases remain in the shared worker.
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

    def _rows(
        self, connection: Connection, query: str, params: dict[str, object]
    ) -> Iterator[Row]:
        # Bound result batches allow cancellation even for databases with large metadata inventories.
        with connection.execute(text(query), params).mappings() as result:
            while rows := result.fetchmany(self.batch_size):
                self._check_cancelled()
                yield from (dict(row) for row in rows)

    def discover(self, scope: DiscoveryScope) -> Iterator[DiscoveryBatch]:
        # SQL Server metadata enumeration is not a transactional DDL snapshot; certify only proven scopes.
        observed: set[str] = set()
        foreign_keys: dict[tuple[str, str], list[JsonValue]] = defaultdict(list)
        try:
            with self._connection() as connection:
                root = dict(connection.execute(text(queries.DATABASE)).mappings().one())
                database = str(root["name"])
                if scope.databases is not None and database not in scope.databases:
                    raise ConnectorConfigurationError()
                db_asset = self._asset("database", database, root)
                yield self._batch([db_asset], scope)
                if not self.container_allowed(db_asset):
                    yield DiscoveryBatch(is_complete=True)
                    return
                selected = set(self.options.schemas or [])
                requested = set(scope.schemas or [])
                schemas = list(self._rows(connection, queries.SCHEMAS, {}))
                if (selected | requested) - {str(s["name"]) for s in schemas}:
                    yield DiscoveryBatch(
                        warnings=("schema_unavailable",), is_complete=False
                    )
                # Build the selected schema plan once for counting and discovery.
                schema_plan = []
                for schema in schemas:
                    self._check_cancelled()
                    name = str(schema["name"])
                    if (selected and name not in selected) or (
                        scope.schemas is not None and name not in requested
                    ):
                        continue
                    asset = self._asset("schema", database, schema, database)
                    schema_plan.append((schema, asset, self.container_allowed(asset)))
                if self.report_work and (scope.include_tables or scope.include_views):
                    schema_ids = [
                        schema["oid"]
                        for schema, _, allowed in schema_plan
                        if allowed and schema["can_view"] and schema["can_select"]
                    ]
                    counts = []
                    if schema_ids:
                        try:
                            counts = list(
                                connection.execute(
                                    text(queries.RELATION_COUNTS).bindparams(
                                        bindparam("schema_ids", expanding=True)
                                    ),
                                    {"schema_ids": schema_ids},
                                ).mappings()
                            )
                        except DBAPIError:
                            connection.rollback()
                            counts = None
                    if counts is not None:
                        tables = views = 0
                        for row in counts:
                            if row["kind"] in {
                                "V",
                            }:
                                views += int(cast(int, row["total"]))
                            else:
                                tables += int(cast(int, row["total"]))
                        yield DiscoveryBatch(
                            work=relation_work(scope, tables=tables, views=views),
                            is_complete=False,
                        )
                for schema, asset, allowed in schema_plan:
                    self._check_cancelled()
                    yield self._batch([asset], scope)
                    if not allowed:
                        continue
                    if not schema["can_view"] or not schema["can_select"]:
                        # sys.objects can silently hide rows. Schema VIEW DEFINITION is required to establish absence.
                        yield self._batch(
                            [],
                            scope,
                            enumeration=DiscoveryEnumeration(
                                container_identity=asset.external_qualified_name,
                                asset_type_codes=("table", "view", "column"),
                                status="forbidden",
                                diagnostic="permission_denied",
                            ),
                            warnings=("permission_denied",),
                        )
                        continue
                    try:
                        yield from self._schema(
                            connection,
                            database,
                            schema,
                            asset,
                            scope,
                            observed,
                            foreign_keys,
                        )
                    except DBAPIError as error:
                        if isinstance(source_error(error), ConnectorConnectionError):
                            raise
                        # Roll back a failed read before proceeding to another independent schema.
                        connection.rollback()
                        yield self._batch(
                            [],
                            scope,
                            enumeration=DiscoveryEnumeration(
                                container_identity=asset.external_qualified_name,
                                asset_type_codes=("table", "view", "column"),
                                status="incomplete",
                                diagnostic="enumeration_failed",
                            ),
                            warnings=("schema_enumeration_failed",),
                        )
                edges = [
                    DiscoveredRelationship(
                        relationship_type_code="foreign_key",
                        source_external_qualified_name=source,
                        target_external_qualified_name=target,
                        metadata_json={"foreign_keys": keys},
                    )
                    for (source, target), keys in foreign_keys.items()
                    if scope.include_relationships
                    and source in observed
                    and target in observed
                ]
                for offset in range(0, len(edges), self.batch_size):
                    self._check_cancelled()
                    yield DiscoveryBatch(
                        relationships=tuple(edges[offset : offset + self.batch_size]),
                        is_complete=False,
                    )
        except (DBAPIError, pyodbc.Error) as error:
            raise source_error(error) from None
        self._check_cancelled()
        yield DiscoveryBatch(is_complete=True)

    def _schema(
        self,
        connection: Connection,
        database: str,
        schema: Row,
        schema_asset: DiscoveredAsset,
        scope: DiscoveryScope,
        observed: set[str],
        foreign_keys: dict[tuple[str, str], list[JsonValue]],
    ) -> Iterator[DiscoveryBatch]:
        # Every relation detail is verified against its listed identity before its children can establish absence.
        complete = True
        listed: set[tuple[str, ...]] = set()
        for relation in self._rows(
            connection, queries.RELATIONS, {"schema_id": schema["oid"]}
        ):
            listed.add(
                tuple(
                    str(relation[key]) for key in ("oid", "name", "create_date", "kind")
                )
            )
            is_view = relation["kind"] == "V"
            if (is_view and not scope.include_views) or (
                not is_view and not scope.include_tables
            ):
                continue
            identity = qualified_name(
                self.source, database, str(schema["name"]), str(relation["name"])
            )
            if not relation["accessible"]:
                complete = False
                yield self._batch(
                    [],
                    scope,
                    enumeration=DiscoveryEnumeration(
                        container_identity=identity,
                        asset_type_codes=("view" if is_view else "table", "column"),
                        status="forbidden",
                        diagnostic="permission_denied",
                    ),
                    warnings=("permission_denied",),
                )
                continue
            # Empty columns after a listing indicate dropped/hidden metadata, never a complete empty relation.
            columns = list(
                self._rows(connection, queries.COLUMNS, {"object_id": relation["oid"]})
            )
            current = (
                connection.execute(
                    text(
                        "SELECT name,create_date FROM sys.objects WHERE object_id=:object_id"
                    ),
                    {"object_id": relation["oid"]},
                )
                .mappings()
                .first()
            )
            if (
                not columns
                or current is None
                or current["name"] != relation["name"]
                or current["create_date"] != relation["create_date"]
            ):
                complete = False
                yield self._batch(
                    [], scope, warnings=("relation_changed_during_discovery",)
                )
                continue
            index_rows = list(
                self._rows(connection, queries.INDEXES, {"object_id": relation["oid"]})
            )
            indexes: dict[int, dict[str, JsonValue]] = {}
            for row in index_rows:
                index = indexes.setdefault(
                    int(cast(int, row["index_id"])),
                    {
                        "name": str(row["name"]),
                        "type": str(row["type_desc"]),
                        "unique": bool(row["is_unique"]),
                        "primary": bool(row["is_primary_key"]),
                        "unique_constraint": bool(row["is_unique_constraint"]),
                        "filter": self._safe(row["filter_definition"]),
                        "columns": [],
                        "included_columns": [],
                    },
                )
                field = "included_columns" if row["is_included_column"] else "columns"
                cast(list[JsonValue], index[field]).append(
                    {
                        "name": str(row["column_name"]),
                        "ordinal_position": int(cast(int, row["key_ordinal"])),
                        "descending": bool(row["is_descending_key"]),
                    }
                )
            for index in indexes.values():
                cast(list[dict[str, JsonValue]], index["columns"]).sort(
                    key=lambda c: int(cast(int, c["ordinal_position"]))
                )
            keys: dict[int, dict[str, JsonValue]] = {}
            for row in self._rows(
                connection, queries.FOREIGN_KEYS, {"object_id": relation["oid"]}
            ):
                key = keys.setdefault(
                    int(cast(int, row["oid"])),
                    {
                        "name": str(row["name"]),
                        "target_schema": str(row["target_schema"]),
                        "target_table": str(row["target_table"]),
                        "delete_action": str(row["delete_action"]),
                        "update_action": str(row["update_action"]),
                        "disabled": bool(row["is_disabled"]),
                        "not_trusted": bool(row["is_not_trusted"]),
                        "column_mappings": [],
                    },
                )
                cast(list[JsonValue], key["column_mappings"]).append(
                    {
                        "source_column": str(row["source_column"]),
                        "target_column": str(row["target_column"]),
                        "ordinal_position": int(cast(int, row["ordinal_position"])),
                    }
                )
            metadata: dict[str, JsonValue] = {
                "provider_type": str(relation["kind"]),
                "provider_created_at": str(relation["create_date"]),
                "primary_key": next(
                    (i for i in indexes.values() if i["primary"]), None
                ),
                "unique_constraints": [
                    i for i in indexes.values() if i["unique_constraint"]
                ],
                "foreign_keys": list(keys.values()),
            }
            if scope.include_indexes:
                metadata["indexes"] = list(indexes.values())
            for key in keys.values():
                target = qualified_name(
                    self.source,
                    database,
                    str(key["target_schema"]),
                    str(key["target_table"]),
                )
                foreign_keys[(identity, target)].append(key)
            if is_view and self.options.include_view_definitions:
                definition = (
                    connection.execute(
                        text(queries.DEFINITION), {"object_id": relation["oid"]}
                    )
                    .mappings()
                    .first()
                )
                if definition and definition["definition"] is not None:
                    metadata["view_definition"] = self._safe(definition["definition"])
                else:
                    yield self._batch(
                        [], scope, warnings=("view_definition_unavailable",)
                    )
            asset = self._asset(
                "view" if is_view else "table",
                database,
                relation,
                database,
                str(schema["name"]),
                metadata=metadata,
                attributes={"view_type": "standard"}
                if is_view
                else {"table_type": "BASE TABLE"},
            )
            yield self._batch([asset], scope)
            observed.add(identity)
            if scope.include_columns:
                for offset in range(0, len(columns), self.batch_size):
                    children = [
                        self._asset(
                            "column",
                            database,
                            column,
                            database,
                            str(schema["name"]),
                            str(relation["name"]),
                            relation=relation,
                            attributes={
                                "data_type": str(column["data_type"]),
                                "native_type": native_type(column),
                                "nullable": bool(column["nullable"]),
                            },
                            metadata=cast(dict[str, JsonValue], self._safe(column)),
                        )
                        for column in columns[offset : offset + self.batch_size]
                    ]
                    yield self._batch(children, scope)
                yield self._batch(
                    [],
                    scope,
                    enumeration=DiscoveryEnumeration(
                        container_identity=identity,
                        asset_type_codes=("column",),
                        status="complete",
                    ),
                )
        # Catalog reads are not a DDL snapshot; an unstable listing must never prove missing assets.
        current_listing = {
            tuple(str(row[key]) for key in ("oid", "name", "create_date", "kind"))
            for row in self._rows(
                connection, queries.RELATIONS, {"schema_id": schema["oid"]}
            )
        }
        if listed != current_listing:
            complete = False
            yield self._batch([], scope, warnings=("schema_changed_during_discovery",))
        yield self._batch(
            [],
            scope,
            enumeration=DiscoveryEnumeration(
                container_identity=schema_asset.external_qualified_name,
                asset_type_codes=tuple(
                    (["table"] if scope.include_tables else [])
                    + (["view"] if scope.include_views else [])
                    + (
                        ["column"]
                        if complete
                        and scope.include_columns
                        and (scope.include_views or scope.include_tables)
                        else []
                    )
                ),
                status="complete" if complete else "incomplete",
            ),
        )
