"""Metadata-only Quack queries, always executed by the remote DuckDB service."""

from collections import defaultdict
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from datetime import UTC, datetime
from time import perf_counter
from typing import cast

import duckdb
from pydantic import JsonValue, SecretStr

from app.connectors.base import MetadataConnector
from app.connectors.duckdb_quack import queries
from app.connectors.duckdb_quack.configuration import (
    DuckDBQuackConnectionOptions,
    endpoint,
    local_host,
)
from app.connectors.duckdb_quack.mapping import external_id, qualified_name
from app.connectors.egress import require_source_destination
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
from app.source_systems.schemas import SourceSystemConnectionRead

Row = dict[str, JsonValue]


class QuackExtensionError(ConnectorConfigurationError):
    error_code: ConnectorErrorCode = "extension_unavailable"
    user_message = "Provision the matching DuckDB httpfs and Quack extensions before connecting; runtime downloads are disabled"


class QuackCertificateError(ConnectorConnectionError):
    error_code: ConnectorErrorCode = "certificate_validation_failed"
    user_message = "Quack TLS verification failed; check HTTPS and the approved certificate fingerprint"


class QuackTimeoutError(ConnectorConnectionError):
    error_code: ConnectorErrorCode = "request_timeout"
    user_message = "The Quack HTTP request timed out; check reachability and the configured request timeout"


class QuackInterruptedError(ConnectorConnectionError):
    error_code: ConnectorErrorCode = "request_interrupted"
    user_message = (
        "The Quack request was interrupted; retry after checking source availability"
    )


class QuackProtocolError(ConnectorConnectionError):
    error_code: ConnectorErrorCode = "protocol_incompatible"
    user_message = "Quack protocol or client/server versions are incompatible; use the approved matching DuckDB version"


def source_error(error: duckdb.Error) -> ConnectorError:
    # Native messages can contain endpoint, query and credential details; only fixed classifications leave this adapter.
    message = str(error).lower()
    if any(
        word in message
        for word in ("unauthorized", "authentication", "invalid token", "401")
    ):
        return ConnectorAuthenticationError()
    if any(word in message for word in ("forbidden", "403", "permission denied")):
        return ConnectorPermissionError()
    if any(word in message for word in ("certificate", "ssl", "tls")):
        return QuackCertificateError()
    if isinstance(error, duckdb.InterruptException) or "interrupted" in message:
        return QuackInterruptedError()
    if any(word in message for word in ("timeout", "timed out")):
        return QuackTimeoutError()
    if any(
        word in message
        for word in ("version mismatch", "incompatible", "protocol version")
    ):
        return QuackProtocolError()
    return ConnectorConnectionError()


def literal(value: str) -> str:
    # Quack binds the outer request, while remote metadata predicates need escaped SQL string literals.
    return "'" + value.replace("'", "''") + "'"


class DuckDBQuackMetadataConnector(MetadataConnector):
    def lineage_provider(
        self, fixture: "LineageFile | None" = None
    ) -> "LineageProvider":
        # Optional lineage reads the connector's native dependency metadata through the shared persistence boundary.
        from app.connectors.duckdb_quack.lineage import provider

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
        # Each scan owns a dedicated in-memory client; the server database file is never opened here.
        require_source_destination(configuration.host, configuration.port)
        self.configuration = configuration
        self.options = DuckDBQuackConnectionOptions.model_validate(
            configuration.connection_options_json.model_dump()
            if configuration.connection_options_json
            else {}
        )
        self.password = password
        self.source = source_system_code
        self.batch_size = max(1, min(batch_size, 1000))
        self.cancelled = is_cancelled or (lambda: False)
        self.address = endpoint(configuration.host, configuration.port)
        if not self.options.tls and (
            not local_host(configuration.host) or self.options.ssl_fingerprint
        ):
            raise ConnectorConfigurationError()

    @property
    def connector_type(self) -> str:
        # The protocol is part of this connector, not a file-based DuckDB mode.
        return "duckdb"

    @property
    def capabilities(self) -> ConnectorCapabilities:
        # Foreign keys and definitions describe metadata, never inferred data-flow lineage.
        return ConnectorCapabilities(
            supports_connection_test=True,
            supports_catalogs=True,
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

    def _check_cancelled(self) -> None:
        # Cooperative cancellation never certifies a partially read scope as complete.
        if self.cancelled():
            raise ConnectorCancelledError()

    @contextmanager
    def _connect(self) -> Iterator[duckdb.DuckDBPyConnection]:
        # Administrators provision signed extensions once; runtime connections cannot download executable extensions.
        with duckdb.connect(
            ":memory:",
            config={
                "threads": 1,
                "memory_limit": "128MB",
                "autoinstall_known_extensions": False,
                "autoload_known_extensions": False,
            },
        ) as connection:
            try:
                connection.execute("LOAD httpfs")
                connection.execute("LOAD quack")
            except duckdb.Error:
                raise QuackExtensionError() from None
            connection.execute("SET http_timeout = ?", [self.options.http_timeout])
            connection.execute("SET http_retries = 0")
            yield connection

    def _clean(self, value: object) -> JsonValue:
        # Preserve native nested metadata while ensuring no source text can echo the stored secret.
        if value is None or isinstance(value, bool | int | float):
            return value
        if isinstance(value, list | tuple):
            return [self._clean(item) for item in value]
        if isinstance(value, dict):
            return {str(key): self._clean(item) for key, item in value.items()}
        secret = self.password.get_secret_value()
        return str(value).replace(secret, "[redacted]") if secret else str(value)

    def _rows(
        self, connection: duckdb.DuckDBPyConnection, query: str, **names: str
    ) -> Iterator[Row]:
        # This is the only discovery execution path: metadata SQL always travels through quack_query to the server.
        self._check_cancelled()
        remote_sql = query.format(
            **{name: literal(value) for name, value in names.items()}
        )
        result = connection.execute(
            "SELECT * FROM quack_query(?, ?, token=?, disable_ssl=?, ssl_fingerprint=?)",
            [
                self.address,
                remote_sql,
                self.password.get_secret_value(),
                not self.options.tls,
                self.options.ssl_fingerprint,
            ],
        )
        labels = [column[0] for column in result.description or []]
        while rows := result.fetchmany(self.batch_size):
            self._check_cancelled()
            for row in rows:
                yield {
                    name: self._clean(value)
                    for name, value in zip(labels, row, strict=True)
                }

    def test_connection(self) -> ConnectionTestResult:
        # A real authenticated remote query distinguishes server context from the local memory client.
        started = perf_counter()
        try:
            with self._connect() as connection:
                result = next(self._rows(connection, queries.CONTEXT))
            return ConnectionTestResult(
                success=result["ok"] == 1,
                checked_at=datetime.now(UTC).replace(tzinfo=None),
                server_version=str(result["server_version"]),
                latency_ms=(perf_counter() - started) * 1000,
                sanitized_message="Remote DuckDB connection over Quack succeeded",
            )
        except duckdb.Error as error:
            raise source_error(error) from None

    def _asset(
        self,
        kind: str,
        row: Row,
        *parents: str,
        metadata: Row | None = None,
        attributes: Row | None = None,
    ) -> DiscoveredAsset:
        # DuckDB does not promise durable object UUIDs; exact remote locators are explicit connector identities.
        name = str(row["name"])
        description = (
            {"description": str(row["description"])}
            if row.get("description") is not None
            else {}
        )
        return DiscoveredAsset(
            asset_type_code=kind,
            name=name,
            external_id=external_id(self.source, kind, *parents, name),
            external_qualified_name=qualified_name(self.source, *parents, name),
            parent_external_qualified_name=qualified_name(self.source, *parents)
            if parents
            else None,
            attributes=attributes or {},
            metadata_json={
                "identity_strategy": "remote_qualified_locator",
                "provider_oid": row.get("provider_oid"),
                **(metadata or {}),
            },
            **description,
        )

    @staticmethod
    def _batch(
        assets: list[DiscoveredAsset],
        scope: DiscoveryScope,
        *,
        enumeration: DiscoveryEnumeration | None = None,
        warnings: tuple[str, ...] = (),
    ) -> DiscoveryBatch:
        # Shared persistence applies field ownership, authorization, domain assignment and lifecycle rules.
        return DiscoveryBatch(
            assets=tuple(assets),
            relationships=tuple(
                DiscoveredRelationship(
                    relationship_type_code="contains",
                    source_external_qualified_name=asset.parent_external_qualified_name,
                    target_external_qualified_name=asset.external_qualified_name,
                )
                for asset in assets
                if scope.include_relationships and asset.parent_external_qualified_name
            ),
            enumerations=(enumeration,) if enumeration else (),
            warnings=warnings,
            is_complete=False,
        )

    def discover(self, scope: DiscoveryScope) -> Iterator[DiscoveryBatch]:
        # Successful scope certificates are emitted only after all required metadata and consistency checks succeed.
        observed: set[str] = set()
        edges: dict[tuple[str, str], list[JsonValue]] = defaultdict(list)
        try:
            with self._connect() as connection:
                catalogs = list(self._rows(connection, queries.CATALOGS))
                # An unavailable selection is not a successful empty source and never authorizes deletion.
                requested_catalogs = set(scope.catalogs or []) | set(
                    scope.databases or []
                )
                if self.configuration.database_name:
                    requested_catalogs.add(self.configuration.database_name)
                if requested_catalogs - {str(row["name"]) for row in catalogs}:
                    yield self._batch(
                        [], scope, warnings=("selected_catalog_unavailable",)
                    )
                # Build the same catalog and schema plan for counting and metadata discovery.
                schema_plan = []
                for catalog_row in catalogs:
                    catalog = str(catalog_row["name"])
                    if (
                        (
                            self.configuration.database_name
                            and catalog != self.configuration.database_name
                        )
                        or (
                            scope.catalogs is not None and catalog not in scope.catalogs
                        )
                        or (
                            scope.databases is not None
                            and catalog not in scope.databases
                        )
                    ):
                        continue
                    root = self._asset("catalog", catalog_row)
                    yield self._batch([root], scope)
                    if not self.container_allowed(root):
                        continue
                    schemas = list(
                        self._rows(connection, queries.SCHEMAS, catalog=catalog)
                    )
                    requested = set(self.options.schemas or []) | set(
                        scope.schemas or []
                    )
                    if requested - {str(row["name"]) for row in schemas}:
                        yield self._batch(
                            [], scope, warnings=("selected_schema_unavailable",)
                        )
                    for schema_row in schemas:
                        schema = str(schema_row["name"])
                        if (
                            self.options.schemas and schema not in self.options.schemas
                        ) or (
                            scope.schemas is not None and schema not in scope.schemas
                        ):
                            continue
                        container = self._asset("schema", schema_row, catalog)
                        yield self._batch([container], scope)
                        if self.container_allowed(container):
                            schema_plan.append((catalog, schema, container))
                if self.report_work and (scope.include_tables or scope.include_views):
                    tables = views = 0
                    try:
                        for catalog, schema, _ in schema_plan:
                            self._check_cancelled()
                            for row in self._rows(
                                connection,
                                queries.RELATION_COUNTS,
                                catalog=catalog,
                                schema=schema,
                            ):
                                if row["kind"] == "view":
                                    views += int(cast(int, row["total"]))
                                else:
                                    tables += int(cast(int, row["total"]))
                    except duckdb.Error:
                        # Discovery can still report provider failures using its existing scope rules.
                        pass
                    else:
                        yield DiscoveryBatch(
                            work=relation_work(scope, tables=tables, views=views),
                            is_complete=False,
                        )
                for catalog, schema, container in schema_plan:
                    self._check_cancelled()
                    try:
                        yield from self._schema(
                            connection,
                            catalog,
                            schema,
                            container,
                            scope,
                            observed,
                            edges,
                        )
                    except duckdb.Error as error:
                        # A failed schema cannot mark prior assets missing; other accessible scopes can finish.
                        failure = source_error(error)
                        yield self._batch(
                            [],
                            scope,
                            enumeration=DiscoveryEnumeration(
                                container_identity=container.external_qualified_name,
                                asset_type_codes=("table", "view", "column"),
                                status="forbidden"
                                if isinstance(failure, ConnectorPermissionError)
                                else "failed",
                                diagnostic="permission_denied"
                                if isinstance(failure, ConnectorPermissionError)
                                else "enumeration_failed",
                            ),
                            warnings=(failure.error_code,),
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
        except duckdb.Error as error:
            raise source_error(error) from None
        self._check_cancelled()
        yield DiscoveryBatch(is_complete=True)

    def _schema(
        self,
        connection: duckdb.DuckDBPyConnection,
        catalog: str,
        schema: str,
        container: DiscoveredAsset,
        scope: DiscoveryScope,
        observed: set[str],
        edges: dict[tuple[str, str], list[JsonValue]],
    ) -> Iterator[DiscoveryBatch]:
        # DuckDB metadata calls are not a transactional source snapshot; detect observed DDL races before reconciliation.
        relations = list(
            self._rows(connection, queries.RELATIONS, catalog=catalog, schema=schema)
        )
        complete = True
        for relation in relations:
            is_view = relation["kind"] == "view"
            if (is_view and not scope.include_views) or (
                not is_view and not scope.include_tables
            ):
                continue
            name = str(relation["name"])
            bound = {"catalog": catalog, "schema": schema, "relation": name}
            columns = list(self._rows(connection, queries.COLUMNS, **bound))
            if not columns:
                complete = False
                yield self._batch(
                    [], scope, warnings=("relation_metadata_unavailable",)
                )
                continue
            keys = list(self._rows(connection, queries.CONSTRAINTS, **bound))
            fk: dict[str, Row] = {}
            for row in self._rows(connection, queries.FOREIGN_KEYS, **bound):
                key = fk.setdefault(
                    str(row["constraint_name"]),
                    {
                        "name": row["constraint_name"],
                        "target_catalog": row["target_catalog"],
                        "target_schema": row["target_schema"],
                        "target_table": row["target_table"],
                        "column_mappings": [],
                        "update_rule": row["update_rule"],
                        "delete_rule": row["delete_rule"],
                    },
                )
                cast(list[JsonValue], key["column_mappings"]).append(
                    {
                        "source_column": row["source_column"],
                        "target_column": row["target_column"],
                        "ordinal_position": row["ordinal_position"],
                    }
                )
            metadata: Row = {
                "provider_type": "VIEW" if is_view else "BASE TABLE",
                "primary_key": next(
                    (key for key in keys if key["constraint_type"] == "PRIMARY KEY"),
                    None,
                ),
                "unique_constraints": [
                    key for key in keys if key["constraint_type"] == "UNIQUE"
                ],
                "check_constraints": [
                    key for key in keys if key["constraint_type"] == "CHECK"
                ],
                "foreign_keys": list(fk.values()),
            }
            if scope.include_indexes:
                metadata["indexes"] = list(
                    self._rows(connection, queries.INDEXES, **bound)
                )
            if is_view and self.options.include_view_definitions:
                definition = next(
                    self._rows(connection, queries.DEFINITION, **bound), None
                )
                if definition and definition["definition"] is not None:
                    metadata["view_definition"] = definition["definition"]
            asset = self._asset(
                "view" if is_view else "table",
                relation,
                catalog,
                schema,
                metadata=metadata,
                attributes={"view_type": "standard"}
                if is_view
                else {"table_type": "BASE TABLE"},
            )
            yield self._batch([asset], scope)
            observed.add(asset.external_qualified_name)
            for key in fk.values():
                target = qualified_name(
                    self.source,
                    str(key["target_catalog"]),
                    str(key["target_schema"]),
                    str(key["target_table"]),
                )
                edges[(asset.external_qualified_name, target)].append(key)
            if scope.include_columns:
                primary = {
                    str(column)
                    for key in keys
                    if key["constraint_type"] == "PRIMARY KEY"
                    for column in cast(list[JsonValue], key["constraint_column_names"])
                }
                for offset in range(0, len(columns), self.batch_size):
                    yield self._batch(
                        [
                            self._asset(
                                "column",
                                column,
                                catalog,
                                schema,
                                name,
                                attributes={
                                    "data_type": column["data_type"],
                                    "native_type": column["data_type"],
                                    "nullable": column["is_nullable"],
                                },
                                metadata={
                                    **column,
                                    "is_primary_key": str(column["name"]) in primary,
                                },
                            )
                            for column in columns[offset : offset + self.batch_size]
                        ],
                        scope,
                    )
        current = list(
            self._rows(connection, queries.RELATIONS, catalog=catalog, schema=schema)
        )

        def fingerprint(
            rows: list[Row],
        ) -> list[tuple[JsonValue, JsonValue, JsonValue]]:
            # Internal OIDs detect changes within this enumeration, without claiming persistent UUID semantics.
            return [(row["name"], row["kind"], row["provider_oid"]) for row in rows]

        complete = complete and fingerprint(current) == fingerprint(relations)
        yield self._batch(
            [],
            scope,
            enumeration=DiscoveryEnumeration(
                container_identity=container.external_qualified_name,
                asset_type_codes=tuple(
                    kind
                    for kind, enabled in [
                        ("table", scope.include_tables),
                        ("view", scope.include_views),
                        (
                            "column",
                            scope.include_columns
                            and (scope.include_tables or scope.include_views),
                        ),
                    ]
                    if enabled
                ),
                status="complete" if complete else "incomplete",
                diagnostic=None if complete else "invalid_metadata",
            ),
            warnings=() if complete else ("source_changed_during_discovery",),
        )
