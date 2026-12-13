"""Read-only PostgreSQL catalog discovery using Psycopg 3 and bounded batches."""

from collections import defaultdict
from collections.abc import Callable, Iterator
from datetime import UTC, datetime
from time import monotonic, perf_counter
from typing import LiteralString, TypedDict, cast
from uuid import uuid4

import psycopg
from psycopg.rows import dict_row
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
    ConnectorDiscoveryError,
    ConnectorError,
    ConnectorErrorCode,
    ConnectorPermissionError,
    ConnectorTimeoutError,
)
from app.connectors.lineage import LineageFile, LineageProvider
from app.connectors.metadata_limits import (
    MAX_DISCOVERY_BATCH_BYTES,
    MAX_METADATA_RECORD_BYTES,
    MetadataLimitError,
    metadata_bytes,
)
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
from app.connectors.postgresql import queries
from app.connectors.postgresql.configuration import PostgreSQLConnectionOptions
from app.connectors.postgresql.connection import SourceConnection
from app.connectors.postgresql.mapping import external_id, qualified_name
from app.connectors.postgresql.settings import postgresql_discovery_settings
from app.source_systems.schemas import SourceSystemConnectionRead


class _Description(TypedDict, total=False):
    # NULL source comments are absence, not permission to clear a maintained Marketplace description.
    description: str | None


class PostgreSQLDatabaseError(ConnectorConfigurationError):
    error_code: ConnectorErrorCode = "database_not_found"
    user_message = "The configured PostgreSQL database does not exist"


def source_error(error: psycopg.Error) -> ConnectorError:
    # SQLSTATE identifies failures without reflecting passwords, SQL definitions or driver connection strings.
    code = error.sqlstate or ""
    # libpq connection failures may not carry SQLSTATE; inspect locally but expose only fixed messages.
    diagnostic = str(error).lower()
    if (
        code.startswith("28")
        or "password authentication failed" in diagnostic
        or "no pg_hba.conf entry" in diagnostic
    ):
        return ConnectorAuthenticationError()
    if code == "3D000" or ("database" in diagnostic and "does not exist" in diagnostic):
        return PostgreSQLDatabaseError()
    if code == "42501":
        return ConnectorPermissionError()
    if code == "57014":
        return ConnectorTimeoutError()
    if isinstance(error, psycopg.OperationalError):
        return ConnectorConnectionError()
    return ConnectorDiscoveryError()


class PostgreSQLMetadataConnector(MetadataConnector):
    def lineage_provider(
        self, fixture: "LineageFile | None" = None
    ) -> "LineageProvider":
        # Optional lineage reads the connector's native dependency metadata through the shared persistence boundary.
        from app.connectors.postgresql.lineage import provider

        return provider(self)

    def __init__(
        self,
        *,
        configuration: SourceSystemConnectionRead,
        password: SecretStr,
        source_system_code: str,
        batch_size: int = 100,
        is_cancelled: Callable[[], bool] | None = None,
        connection_timeout: int = 10,
    ) -> None:
        # Credentials stay in the existing encrypted configuration path and are revealed only to the driver.
        if (
            configuration.connector_type != "postgresql"
            or not configuration.database_name
            or not configuration.username
        ):
            raise ConnectorConfigurationError()
        require_source_destination(configuration.host, configuration.port)
        # An omitted mode uses the connector's hostname-verifying default.
        self._require_tls = require_authenticated_source_tls(
            verified=configuration.ssl_mode in {None, "verify-full"}
        )
        self.configuration = configuration
        self.options = PostgreSQLConnectionOptions.model_validate(
            configuration.connection_options_json.model_dump(exclude_unset=True)
            if configuration.connection_options_json
            else {}
        )
        self.password = password
        self.source = source_system_code
        self.batch_size = max(1, min(batch_size, 1000))
        self.cancelled = is_cancelled or (lambda: False)
        self.timeout = min(self.options.connect_timeout, connection_timeout)
        self.limits = postgresql_discovery_settings()
        self._deadline = monotonic() + self.limits.scan_timeout_seconds
        self._received_metadata_bytes = 0

    @property
    def connector_type(self) -> str:
        # Registry dispatch uses a stable connector code, independent of the target database name.
        return "postgresql"

    @property
    def capabilities(self) -> ConnectorCapabilities:
        # PostgreSQL catalog metadata does not establish provider-reported lineage or exact business row counts.
        return ConnectorCapabilities(
            supports_connection_test=True,
            supports_catalogs=False,
            supports_schemas=True,
            supports_tables=True,
            supports_views=True,
            supports_columns=True,
            supports_primary_keys=True,
            supports_foreign_keys=True,
            supports_indexes=False,
            supports_comments=True,
            supports_row_count=False,
            supports_incremental_scan=False,
        )

    def _connect(self) -> SourceConnection:
        # Keyword arguments avoid interpolated DSNs; only validated integers enter server startup options.
        mode = self.configuration.ssl_mode or "verify-full"
        if mode not in {
            "disable",
            "allow",
            "prefer",
            "require",
            "verify-ca",
            "verify-full",
        }:
            raise ConnectorConfigurationError()
        # libpq can prefer GSS encryption over TLS, which would skip the certificate check.
        self._deadline = monotonic() + self.limits.scan_timeout_seconds
        self._received_metadata_bytes = 0
        self._check_cancelled()
        connection = SourceConnection.connect(
            host=self.configuration.host,
            port=self.configuration.port,
            dbname=self.configuration.database_name,
            user=self.configuration.username,
            password=self.password.get_secret_value(),
            sslmode=mode,
            connect_timeout=self.timeout,
            options=f"-c statement_timeout={self.options.statement_timeout} -c default_transaction_read_only=on",
            row_factory=dict_row,
            gssencmode="disable" if self._require_tls else None,
        )
        # The client enforces the saved statement budget even when an untrusted source ignores its server-side setting.
        connection.operation_seconds = self.options.statement_timeout / 1000
        connection.deadline = self._deadline
        connection.cancelled = lambda: self.cancelled()
        return connection

    def _check_cancelled(self) -> None:
        # Cancellation never emits a successful completion boundary for unseen objects.
        if self.cancelled():
            raise ConnectorCancelledError()
        if monotonic() >= self._deadline:
            raise ConnectorTimeoutError()

    def _accept_row(self, row: dict[str, object]) -> dict[str, object]:
        # Size refusals are failures, never successful empty observations that could authorize missing detection.
        try:
            size = metadata_bytes(row)
        except MetadataLimitError:
            raise ConnectorDiscoveryError() from None
        self._received_metadata_bytes += size
        if (
            row.get("__metadata_oversized")
            or self._received_metadata_bytes > self.limits.max_scan_bytes
        ):
            raise ConnectorDiscoveryError()
        return {
            key: value for key, value in row.items() if key != "__metadata_oversized"
        }

    def _pages(
        self,
        connection: psycopg.Connection[dict[str, object]],
        query: LiteralString,
        parameters: tuple[object, ...] = (),
    ) -> Iterator[list[dict[str, object]]]:
        # Server cursors prevent execute() from buffering an entire source catalogue before fetchmany() can limit it.
        count = min(
            self.batch_size, MAX_DISCOVERY_BATCH_BYTES // MAX_METADATA_RECORD_BYTES
        )
        with connection.cursor(name="marketplace_" + uuid4().hex) as cursor:
            cursor.execute(query, parameters)
            while rows := cursor.fetchmany(count):
                self._check_cancelled()
                try:
                    accepted = [self._accept_row(row) for row in rows]
                except ConnectorDiscoveryError:
                    # Do not let a hostile source stall cursor or transaction cleanup after a size refusal.
                    connection.close()
                    raise
                yield accepted

    def _all_rows(
        self,
        connection: psycopg.Connection[dict[str, object]],
        query: LiteralString,
        parameters: tuple[object, ...] = (),
    ) -> list[dict[str, object]]:
        # Schema plans and structural keys need a bounded local collection, unlike streamed relations and columns.
        result: list[dict[str, object]] = []
        size = 0
        for page in self._pages(connection, query, parameters):
            size += sum(metadata_bytes(row) for row in page)
            if size > MAX_DISCOVERY_BATCH_BYTES:
                connection.close()
                raise ConnectorDiscoveryError()
            result.extend(page)
        return result

    def _groups[T: DiscoveredAsset | DiscoveredRelationship](
        self, records: list[T]
    ) -> Iterator[list[T]]:
        # Leave room for containment and envelope fields while grouping output by bytes as well as row count.
        group: list[T] = []
        size = 0
        for record in records:
            cost = metadata_bytes(record.model_dump(mode="json"))
            if group and (
                len(group) >= self.batch_size
                or size + cost > MAX_DISCOVERY_BATCH_BYTES // 2
            ):
                yield group
                group, size = [], 0
            group.append(record)
            size += cost
        if group:
            yield group

    def _safe(self, value: object) -> JsonValue:
        # Preserve actual source text while preventing the active credential from appearing in metadata.
        try:
            metadata_bytes(value)
        except MetadataLimitError:
            raise ConnectorDiscoveryError() from None
        secret = self.password.get_secret_value()

        def redact(item: object) -> JsonValue:
            # Traverse only the already bounded provider value, without rechecking each subtree.
            if isinstance(item, str):
                return item.replace(secret, "[redacted]") if secret else item
            if item is None or isinstance(item, bool | int | float):
                return item
            if isinstance(item, list):
                return [redact(child) for child in item]
            if isinstance(item, dict):
                return {str(key): redact(child) for key, child in item.items()}
            return str(item)

        return redact(value)

    def test_connection(self) -> ConnectionTestResult:
        # A real read-only connection and lightweight query verify reachability and database access.
        started = perf_counter()
        try:
            with self._connect() as connection:
                row = connection.execute(
                    "SELECT 1 AS ok, current_setting('server_version_num')::int AS version"
                ).fetchone()
                if not row or row["ok"] != 1:
                    raise ConnectorConnectionError()
                version = int(cast(int, row["version"]))
            return ConnectionTestResult(
                success=True,
                checked_at=datetime.now(UTC).replace(tzinfo=None),
                server_version=f"{version // 10000}.{version % 10000}",
                latency_ms=(perf_counter() - started) * 1000,
                sanitized_message="PostgreSQL connection succeeded",
            )
        except psycopg.Error as error:
            raise source_error(error) from None

    def _asset(
        self,
        kind: str,
        database: str,
        row: dict[str, object],
        *parents: str,
        position: int | None = None,
        attributes: dict[str, JsonValue] | None = None,
        metadata: dict[str, JsonValue] | None = None,
    ) -> DiscoveredAsset:
        # Provider IDs are scoped to the configured source and database; qualified names retain original spelling.
        name = str(row["name"])
        description: _Description = {}
        if row.get("description") is not None:
            description["description"] = str(self._safe(row["description"]))
        return DiscoveredAsset(
            asset_type_code=kind,
            name=name,
            external_id=external_id(
                database,
                "relation" if kind in {"table", "view", "column"} else kind,
                int(cast(int, row["oid"])),
                position,
            ),
            external_qualified_name=qualified_name(self.source, *parents, name),
            parent_external_qualified_name=qualified_name(self.source, *parents)
            if parents
            else None,
            **description,
            attributes=attributes or {},
            metadata_json=metadata or {},
        )

    @staticmethod
    def _batch(
        assets: list[DiscoveredAsset],
        *,
        enumeration: DiscoveryEnumeration | None = None,
        warnings: tuple[str, ...] = (),
        include_relationships: bool = True,
    ) -> DiscoveryBatch:
        # Shared persistence owns all writes, containment, progress and policy enforcement.
        return DiscoveryBatch(
            assets=tuple(assets),
            relationships=tuple(
                DiscoveredRelationship(
                    relationship_type_code="contains",
                    source_external_qualified_name=a.parent_external_qualified_name,
                    target_external_qualified_name=a.external_qualified_name,
                )
                for a in assets
                if include_relationships
                and a.parent_external_qualified_name is not None
            ),
            enumerations=(enumeration,) if enumeration else (),
            warnings=warnings,
            is_complete=False,
        )

    def discover(self, scope: DiscoveryScope) -> Iterator[DiscoveryBatch]:
        # One repeatable-read snapshot prevents catalog paging from observing a mixture of schema versions.
        observed: set[str] = set()
        foreign_keys: dict[tuple[str, str], list[JsonValue]] = defaultdict(list)
        try:
            with self._connect() as connection:
                connection.execute(
                    "SET TRANSACTION ISOLATION LEVEL REPEATABLE READ READ ONLY"
                )
                root = connection.execute(queries.DATABASE).fetchone()
                if root is None:
                    raise ConnectorConfigurationError()
                root = self._accept_row(root)
                database = str(root["name"])
                if scope.databases is not None and database not in scope.databases:
                    raise ConnectorConfigurationError()
                db_asset = self._asset("database", database, root)
                yield self._batch(
                    [db_asset], include_relationships=scope.include_relationships
                )
                if not self.container_allowed(db_asset):
                    yield DiscoveryBatch(is_complete=True)
                    return
                selected = set(self.options.schemas or [])
                requested = set(scope.schemas or [])
                schemas = self._all_rows(connection, queries.SCHEMAS)
                names = {str(row["name"]) for row in schemas}
                if (selected | requested) - names:
                    # A requested inaccessible/missing schema is explicit, never a successful empty selection.
                    yield DiscoveryBatch(
                        warnings=("schema_unavailable",), is_complete=False
                    )
                # Build the selected schema plan once for counting and discovery.
                schema_plan = []
                for schema in schemas:
                    self._check_cancelled()
                    schema_name = str(schema["name"])
                    if (selected and schema_name not in selected) or (
                        scope.schemas is not None and schema_name not in requested
                    ):
                        continue
                    schema_asset = self._asset("schema", database, schema, database)
                    schema_plan.append(
                        (schema, schema_asset, self.container_allowed(schema_asset))
                    )
                if self.report_work and (scope.include_tables or scope.include_views):
                    schema_ids = [
                        schema["oid"]
                        for schema, _, allowed in schema_plan
                        if allowed and schema["accessible"]
                    ]
                    counts = []
                    if schema_ids:
                        try:
                            with connection.transaction():
                                counts = self._all_rows(
                                    connection, queries.RELATION_COUNTS, (schema_ids,)
                                )
                        except psycopg.Error:
                            counts = None
                    if counts is not None:
                        tables = views = 0
                        for row in counts:
                            if row["kind"] in {"v", "m"}:
                                views += int(cast(int, row["total"]))
                            else:
                                tables += int(cast(int, row["total"]))
                        yield DiscoveryBatch(
                            work=relation_work(scope, tables=tables, views=views),
                            is_complete=False,
                        )
                for schema, schema_asset, allowed in schema_plan:
                    self._check_cancelled()
                    yield self._batch(
                        [schema_asset],
                        include_relationships=scope.include_relationships,
                    )
                    if not allowed:
                        continue
                    if not schema["accessible"]:
                        yield self._batch(
                            [],
                            enumeration=DiscoveryEnumeration(
                                container_identity=schema_asset.external_qualified_name,
                                asset_type_codes=("table", "view", "column"),
                                status="forbidden",
                                diagnostic="permission_denied",
                            ),
                            warnings=("permission_denied",),
                        )
                        continue
                    try:
                        with connection.transaction():
                            yield from self._schema(
                                connection,
                                database,
                                schema,
                                schema_asset,
                                scope,
                                observed,
                                foreign_keys,
                            )
                    except psycopg.Error as error:
                        if isinstance(source_error(error), ConnectorConnectionError):
                            raise
                        yield self._batch(
                            [],
                            enumeration=DiscoveryEnumeration(
                                container_identity=schema_asset.external_qualified_name,
                                asset_type_codes=("table", "view", "column"),
                                status="incomplete",
                                diagnostic="enumeration_failed",
                            ),
                            warnings=("schema_enumeration_failed",),
                        )
                # Keys are structural references, not inferred lineage. Both endpoints must have been discovered.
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
                for group in self._groups(edges):
                    self._check_cancelled()
                    yield DiscoveryBatch(
                        relationships=tuple(group),
                        is_complete=False,
                    )
        except psycopg.Error as error:
            raise source_error(error) from None
        self._check_cancelled()
        yield DiscoveryBatch(is_complete=True)

    def _schema(
        self,
        connection: psycopg.Connection[dict[str, object]],
        database: str,
        schema: dict[str, object],
        schema_asset: DiscoveredAsset,
        scope: DiscoveryScope,
        observed: set[str],
        foreign_keys: dict[tuple[str, str], list[JsonValue]],
    ) -> Iterator[DiscoveryBatch]:
        # Namespace selection does not assign another Data Domain; all Assets inherit the source's domain.
        complete = True
        for rows in self._pages(connection, queries.RELATIONS, (schema["oid"],)):
            for relation in rows:
                self._check_cancelled()
                is_view = relation["kind"] in {"v", "m"}
                if (is_view and not scope.include_views) or (
                    not is_view and not scope.include_tables
                ):
                    continue
                kind = "view" if is_view else "table"
                relation_name = str(relation["name"])
                identity = qualified_name(
                    self.source, database, str(schema["name"]), relation_name
                )
                if not relation["accessible"]:
                    complete = False
                    yield self._batch(
                        [],
                        enumeration=DiscoveryEnumeration(
                            container_identity=identity,
                            asset_type_codes=(kind, "column"),
                            status="forbidden",
                            diagnostic="permission_denied",
                        ),
                        warnings=("permission_denied",),
                    )
                    continue
                keys = self._all_rows(connection, queries.KEYS, (relation["oid"],))
                metadata: dict[str, JsonValue] = {
                    "provider_type": str(relation["kind"]),
                    "is_partition": bool(relation["is_partition"]),
                    "primary_key": None,
                    "foreign_keys": [],
                    "unique_constraints": [],
                }
                for key in keys:
                    normalized = cast(dict[str, JsonValue], self._safe(key))
                    if key["kind"] == "p":
                        metadata["primary_key"] = normalized
                    elif key["kind"] == "u":
                        cast(list[JsonValue], metadata["unique_constraints"]).append(
                            normalized
                        )
                    elif key["kind"] == "f":
                        normalized["column_mappings"] = [
                            {
                                "source_column": str(source),
                                "target_column": str(target),
                                "ordinal_position": index + 1,
                            }
                            for index, (source, target) in enumerate(
                                zip(
                                    cast(list[str], key["columns"]),
                                    cast(list[str], key["target_columns"]),
                                    strict=True,
                                )
                            )
                        ]
                        cast(list[JsonValue], metadata["foreign_keys"]).append(
                            normalized
                        )
                        target = qualified_name(
                            self.source,
                            database,
                            str(key["target_schema"]),
                            str(key["target_table"]),
                        )
                        foreign_keys[(identity, target)].append(normalized)
                if is_view and self.options.include_view_definitions:
                    definitions = self._all_rows(
                        connection, queries.DEFINITION, (relation["oid"],)
                    )
                    if definitions:
                        metadata["view_definition"] = self._safe(
                            definitions[0]["definition"]
                        )
                attributes: dict[str, JsonValue] = (
                    {
                        "view_type": "materialized"
                        if relation["kind"] == "m"
                        else "standard"
                    }
                    if is_view
                    else {
                        "table_type": "PARTITIONED TABLE"
                        if relation["kind"] == "p"
                        else "BASE TABLE"
                    }
                )
                asset = self._asset(
                    kind,
                    database,
                    relation,
                    database,
                    str(schema["name"]),
                    attributes=attributes,
                    metadata=metadata,
                )
                yield self._batch(
                    [asset], include_relationships=scope.include_relationships
                )
                observed.add(identity)
                if scope.include_columns:
                    for columns in self._pages(
                        connection, queries.COLUMNS, (relation["oid"],)
                    ):
                        self._check_cancelled()
                        assets = [
                            self._asset(
                                "column",
                                database,
                                {**column, "oid": relation["oid"]},
                                database,
                                str(schema["name"]),
                                relation_name,
                                position=int(cast(int, column["position"])),
                                attributes={
                                    "data_type": str(column["data_type"]),
                                    "native_type": str(column["native_type"]),
                                    "nullable": bool(column["nullable"]),
                                },
                                metadata=cast(dict[str, JsonValue], self._safe(column)),
                            )
                            for column in columns
                        ]
                        for group in self._groups(assets):
                            yield self._batch(
                                group, include_relationships=scope.include_relationships
                            )
                    yield self._batch(
                        [],
                        enumeration=DiscoveryEnumeration(
                            container_identity=identity,
                            asset_type_codes=("column",),
                            status="complete",
                        ),
                    )
        yield self._batch(
            [],
            enumeration=DiscoveryEnumeration(
                container_identity=schema_asset.external_qualified_name,
                asset_type_codes=tuple(
                    (["table"] if scope.include_tables else [])
                    + (["view"] if scope.include_views else [])
                    + (
                        ["column"]
                        if complete
                        and scope.include_columns
                        and (scope.include_tables or scope.include_views)
                        else []
                    )
                ),
                status="complete" if complete else "incomplete",
            ),
        )
