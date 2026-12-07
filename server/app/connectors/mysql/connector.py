"""Read-only, paged discovery using a dedicated synchronous source engine."""

import re
from collections.abc import Callable, Iterator
from datetime import UTC, datetime
from time import perf_counter

from mysql.connector import Error as MySQLError
from pydantic import JsonValue, SecretStr, TypeAdapter, ValidationError
from sqlalchemy import URL, create_engine, text
from sqlalchemy.engine import Connection, Engine
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.pool import NullPool
from sqlalchemy.sql.elements import TextClause

from app.connectors.base import MetadataConnector
from app.connectors.egress import (
    require_authenticated_source_tls,
    require_source_destination,
)
from app.connectors.errors import (
    ConnectorAuthenticationError,
    ConnectorConfigurationError,
    ConnectorConnectionError,
    ConnectorDiscoveryError,
    ConnectorError,
    ConnectorPermissionError,
)
from app.connectors.lineage import LineageFile, LineageProvider
from app.connectors.models import (
    ConnectionTestResult,
    ConnectorCapabilities,
    DiscoveredAsset,
    DiscoveredRelationship,
    DiscoveryBatch,
    DiscoveryScope,
    relation_work,
)
from app.connectors.mysql import queries
from app.connectors.mysql.mapping import (
    SYSTEM_DATABASES,
    MetadataRow,
    column_asset,
    database_asset,
    index_metadata,
    integer_value,
    key_metadata,
    table_asset,
    text_value,
)
from app.source_systems.model import SourceSystemConnection
from app.source_systems.schemas import (
    Code,
    MySQLConnectionOptions,
    SourceSystemConnectionCreate,
    SourceSystemConnectionRead,
)

MYSQL_CAPABILITIES = ConnectorCapabilities(
    supports_connection_test=True,
    supports_catalogs=False,
    supports_schemas=False,
    supports_tables=True,
    supports_views=True,
    supports_columns=True,
    supports_primary_keys=True,
    supports_foreign_keys=True,
    supports_indexes=True,
    supports_comments=True,
    supports_row_count=True,
    supports_incremental_scan=False,
)


def _rows(
    connection: Connection,
    statement: TextClause,
    parameters: dict[str, object] | None = None,
) -> list[MetadataRow]:
    return [
        {str(key): value for key, value in row.items()}
        for row in connection.execute(statement, parameters or {}).mappings()
    ]


def _source_error(error: Exception, *, connecting: bool = False) -> ConnectorError:
    original = getattr(error, "orig", error)
    errno = getattr(original, "errno", None)
    if errno in {1045, 1698, 2059, 2061}:
        return ConnectorAuthenticationError()
    if errno in {1044, 1142, 1143, 1227, 1370}:
        return ConnectorPermissionError()
    if errno in {1049, 1115, 1231, 2026} or isinstance(error, ValueError | TypeError):
        return ConnectorConfigurationError()
    if (
        connecting
        or errno
        in {
            1040,
            1053,
            1158,
            1159,
            1160,
            1161,
            1205,
            2002,
            2003,
            2005,
            2006,
            2013,
            2055,
            3024,
        }
        or isinstance(error, OSError | TimeoutError)
    ):
        return ConnectorConnectionError()
    return ConnectorDiscoveryError()


class MySQLMetadataConnector(MetadataConnector):
    def lineage_provider(
        self, fixture: "LineageFile | None" = None
    ) -> "LineageProvider":
        # Optional lineage reads the connector's native dependency metadata through the shared persistence boundary.
        from app.connectors.mysql.lineage import provider

        return provider(self)

    # Compatible adapters replace only dictionary differences; connection ownership and paging remain shared.
    base_table_types: tuple[str, ...] = ("BASE TABLE",)
    table_query = queries.TABLES
    index_query = queries.INDEXES

    def _normalize_asset(self, asset: DiscoveredAsset) -> DiscoveredAsset:
        # MySQL keeps its existing publication/update contract unless an adapter explicitly opts into stewardship.
        return asset

    def _page_metadata(
        self, connection: Connection, params: dict[str, object]
    ) -> dict[str, dict[str, JsonValue]]:
        # Additional provider constraints are optional adapter metadata, not shared orchestration branches.
        return {}

    def _error(self, error: Exception, *, connecting: bool = False) -> ConnectorError:
        # Existing MySQL errors retain their established fixed public messages.
        return _source_error(error, connecting=connecting)

    @property
    def connector_type(self) -> str:
        return "mysql"

    @property
    def capabilities(self) -> ConnectorCapabilities:
        return MYSQL_CAPABILITIES

    def __init__(
        self,
        configuration: SourceSystemConnection | SourceSystemConnectionRead,
        password: SecretStr,
        source_system_code: str,
        *,
        batch_size: int = 100,
        is_cancelled: Callable[[], bool] | None = None,
        connection_timeout: int = 10,
    ) -> None:
        try:
            config = SourceSystemConnectionRead.model_validate(
                configuration
            ).model_copy(deep=True)
            # Read schemas deliberately expose data without applying all write constraints.
            SourceSystemConnectionCreate.model_validate(
                {
                    field: getattr(config, field)
                    for field in (
                        "connector_type",
                        "host",
                        "port",
                        "database_name",
                        "username",
                        "ssl_mode",
                        "connection_options_json",
                        "is_enabled",
                    )
                }
            )
            code = TypeAdapter(Code).validate_python(source_system_code)
        except ValidationError:
            raise ConnectorConfigurationError() from None
        if (
            config.connector_type != self.connector_type
            or not config.is_enabled
            or not isinstance(password, SecretStr)
            or not password.get_secret_value().strip()
            or isinstance(batch_size, bool)
            or not isinstance(batch_size, int)
            or not 1 <= batch_size <= 1000
            or isinstance(connection_timeout, bool)
            or not isinstance(connection_timeout, int)
            or not 1 <= connection_timeout <= 300
            or config.ssl_mode
            not in (
                None,
                "disabled",
                "preferred",
                "required",
                "verify_ca",
                "verify_identity",
            )
        ):
            raise ConnectorConfigurationError()
        require_source_destination(config.host, config.port)
        self._configuration = config
        options = config.connection_options_json or MySQLConnectionOptions()
        if not isinstance(options, MySQLConnectionOptions):
            raise ConnectorConfigurationError()
        # Select the driver implementation that rejects missing TLS support before authentication.
        self._require_tls = require_authenticated_source_tls(
            verified=config.ssl_mode == "verify_identity"
            and options.verify_server_certificate
        )
        self._options: MySQLConnectionOptions = options
        if (
            config.ssl_mode in {"verify_ca", "verify_identity"}
            and not self._options.verify_server_certificate
        ):
            raise ConnectorConfigurationError()
        self._password = password
        self._source_system_code = code
        self._batch_size = batch_size
        self._is_cancelled = is_cancelled
        self._connection_timeout = connection_timeout

    def _engine(self) -> Engine:
        config = self._configuration
        options = self._options
        url = URL.create(
            "mysql+mysqlconnector",
            username=config.username,
            password=self._password.get_secret_value(),
            host=config.host,
            port=config.port,
            # Scope selection is done through INFORMATION_SCHEMA, not USE.
            database=None,
        )
        args: dict[str, object] = {
            "connection_timeout": options.connect_timeout or self._connection_timeout,
            "read_timeout": options.read_timeout or 30,
            "write_timeout": options.write_timeout or 30,
            "charset": options.charset or "utf8mb4",
            "allow_local_infile": False,
            "ssl_disabled": config.ssl_mode == "disabled",
        }
        if self._require_tls:
            args["use_pure"] = True
        if config.ssl_mode != "disabled":
            args["ssl_verify_cert"] = options.verify_server_certificate
            args["ssl_verify_identity"] = (
                options.verify_server_certificate and config.ssl_mode != "verify_ca"
            )
            if options.ssl_ca is not None:
                args["ssl_ca"] = options.ssl_ca
        try:
            return create_engine(
                url,
                connect_args=args,
                poolclass=NullPool,
                pool_pre_ping=True,
                hide_parameters=True,
                echo=False,
            )
        except (SQLAlchemyError, MySQLError, ValueError, TypeError) as error:
            raise self._error(error, connecting=True) from None

    def _check_source(self, connection: Connection) -> str:
        version = connection.scalar(text("SELECT VERSION()"))
        if not isinstance(version, str) or "mariadb" in version.lower():
            raise ConnectorConfigurationError()
        match = re.match(r"^(8\.\d+\.\d+)(?:\D|$)", version)
        if match is None:
            raise ConnectorConfigurationError()
        if self._configuration.ssl_mode not in {"disabled", "preferred"}:
            cipher = connection.execute(
                text("SHOW SESSION STATUS LIKE 'Ssl_cipher'")
            ).one()
            if not cipher[1]:
                raise ConnectorConfigurationError()
        return match[1]

    def test_connection(self) -> ConnectionTestResult:
        engine = self._engine()
        started = perf_counter()
        try:
            with engine.connect() as connection:
                if connection.scalar(text("SELECT 1")) != 1:
                    raise ConnectorConnectionError()
                version = self._check_source(connection)
            return ConnectionTestResult(
                success=True,
                checked_at=datetime.now(UTC).replace(tzinfo=None),
                server_version=version,
                latency_ms=(perf_counter() - started) * 1000,
                sanitized_message="Connected successfully",
            )
        except (SQLAlchemyError, MySQLError, OSError, ValueError, TypeError) as error:
            raise self._error(error, connecting=True) from None
        finally:
            engine.dispose()

    def _cancelled(self) -> bool:
        return self._is_cancelled is not None and self._is_cancelled()

    def _batch(self, assets: list[DiscoveredAsset]) -> DiscoveryBatch:
        # Adapter normalization runs before persistence and before containment endpoints are emitted.
        assets = [self._normalize_asset(asset) for asset in assets]
        return DiscoveryBatch(
            assets=tuple(assets),
            relationships=tuple(
                DiscoveredRelationship(
                    relationship_type_code=asset.parent_relationship_type_code,
                    source_external_qualified_name=asset.parent_external_qualified_name,
                    target_external_qualified_name=asset.external_qualified_name,
                )
                for asset in assets
                if asset.parent_external_qualified_name is not None
            ),
            is_complete=False,
        )

    def discover(self, scope: DiscoveryScope) -> Iterator[DiscoveryBatch]:
        if self._cancelled():
            yield DiscoveryBatch(warnings=("Discovery cancelled",), is_complete=False)
            return
        engine = self._engine()
        connecting = True
        try:
            with engine.connect() as connection:
                self._check_source(connection)
                connecting = False
                # MySQL databases and schemas are synonyms; both filters intersect.
                databases = _rows(connection, queries.DATABASES)
                requested = scope.databases
                if requested is None and self._configuration.database_name is not None:
                    requested = (self._configuration.database_name,)
                visible = {text_value(row["schema_name"]) for row in databases}
                for selected in (requested, scope.schemas):
                    if selected is not None:
                        required = {
                            name
                            for name in selected
                            if self._options.include_system_databases
                            or name.lower() not in SYSTEM_DATABASES
                        }
                        if not required <= visible:
                            raise ConnectorPermissionError()
                # Apply the same database selection and policy to the work count and scan.
                roots = [
                    database_asset(
                        self._source_system_code, row, scheme=self.connector_type
                    )
                    for row in databases
                    if (
                        requested is None or text_value(row["schema_name"]) in requested
                    )
                    and (
                        scope.schemas is None
                        or text_value(row["schema_name"]) in scope.schemas
                    )
                    and (
                        self._options.include_system_databases
                        or text_value(row["schema_name"]).lower()
                        not in SYSTEM_DATABASES
                    )
                ]
                allowed = {root.name for root in roots if self.container_allowed(root)}
                if self.report_work and (scope.include_tables or scope.include_views):
                    table_count = view_count = 0
                    try:
                        for database in sorted(allowed):
                            if self._cancelled():
                                yield DiscoveryBatch(
                                    warnings=("Discovery cancelled",), is_complete=False
                                )
                                return
                            for row in _rows(
                                connection,
                                queries.RELATION_COUNTS,
                                {"database": database},
                            ):
                                if row["table_type"] in self.base_table_types:
                                    table_count += integer_value(row["total"])
                                elif row["table_type"] in ("VIEW", "SYSTEM VIEW"):
                                    view_count += integer_value(row["total"])
                    except (SQLAlchemyError, MySQLError):
                        # Keep provider metadata discovery available if only the count fails.
                        connection.rollback()
                    else:
                        yield DiscoveryBatch(
                            work=relation_work(
                                scope, tables=table_count, views=view_count
                            ),
                            is_complete=False,
                        )
                for root in roots:
                    database = root.name
                    if self._cancelled():
                        yield DiscoveryBatch(
                            warnings=("Discovery cancelled",), is_complete=False
                        )
                        return
                    yield self._batch([root])
                    # Explicitly excluded databases retain their names but never enumerate tables.
                    if database in allowed:
                        yield from self._database_batches(connection, database, scope)
                    if self._cancelled():
                        yield DiscoveryBatch(
                            warnings=("Discovery cancelled",), is_complete=False
                        )
                        return
        except (SQLAlchemyError, MySQLError, OSError, ValueError, TypeError) as error:
            raise self._error(error, connecting=connecting) from None
        finally:
            engine.dispose()
        # No final success marker is emitted after an exception or generator.close().
        yield DiscoveryBatch(is_complete=True)

    def _database_batches(
        self, connection: Connection, database: str, scope: DiscoveryScope
    ) -> Iterator[DiscoveryBatch]:
        # Provider-specific table kinds share the same bounded paging lifecycle.
        table_types = []
        if scope.include_tables:
            table_types.extend(self.base_table_types)
        if scope.include_views:
            table_types.extend(("VIEW", "SYSTEM VIEW"))
        if not table_types:
            return
        after_table = ""
        while not self._cancelled():
            rows = _rows(
                connection,
                self.table_query,
                {
                    "database": database,
                    "after_table": after_table,
                    "table_types": table_types,
                    "page_size": self._batch_size,
                },
            )
            if not rows:
                return
            tables = [text_value(row["table_name"]) for row in rows]
            params: dict[str, object] = {"database": database, "tables": tables}
            views = {
                text_value(row["table_name"]): row
                for row in _rows(
                    connection,
                    queries.VIEW_DEFINITIONS
                    if self._options.include_view_definitions
                    else queries.VIEWS,
                    params,
                )
            }
            # Both metadata reads stay bounded to this table page, independent of the number of keys.
            keys = key_metadata(
                self._source_system_code,
                _rows(connection, queries.KEYS, params),
                self._password,
                referential_constraints=_rows(
                    connection, queries.FOREIGN_KEY_RULES, params
                ),
                scheme=self.connector_type,
            )
            indexes = (
                index_metadata(
                    _rows(connection, self.index_query, params),
                    self._password,
                )
                if scope.include_indexes
                else None
            )
            # Provider-specific constraints are read once per bounded page.
            for name, extra in self._page_metadata(connection, params).items():
                keys.setdefault(name, {}).update(extra)
            assets = []
            for row in rows:
                name = text_value(row["table_name"])
                if row["table_type"] in ("VIEW", "SYSTEM VIEW"):
                    view = views.get(name)
                    if view is None or (
                        self._options.include_view_definitions
                        and view["view_definition"] is None
                    ):
                        raise ConnectorPermissionError()
                else:
                    view = {}
                assets.append(
                    table_asset(
                        self._source_system_code,
                        database,
                        {**row, **view},
                        password=self._password,
                        keys=keys.get(name, {"primary_key": None, "foreign_keys": []}),
                        indexes=indexes.get(name, []) if indexes is not None else None,
                        include_relationships=scope.include_relationships,
                        scheme=self.connector_type,
                    )
                )
            yield self._batch(assets)
            if scope.include_columns:
                yield from self._column_batches(connection, database, tables, scope)
            after_table = tables[-1]

    def _column_batches(
        self,
        connection: Connection,
        database: str,
        tables: list[str],
        scope: DiscoveryScope,
    ) -> Iterator[DiscoveryBatch]:
        after_table = ""
        after_column = 0
        seen_tables: set[str] = set()
        while not self._cancelled():
            rows = _rows(
                connection,
                queries.COLUMNS,
                {
                    "database": database,
                    "tables": tables,
                    "after_table": after_table,
                    "after_column": after_column,
                    "page_size": self._batch_size,
                },
            )
            if not rows:
                if seen_tables != set(tables):
                    raise ConnectorDiscoveryError()
                return
            assets = [
                column_asset(
                    self._source_system_code,
                    database,
                    row,
                    password=self._password,
                    include_relationships=scope.include_relationships,
                    scheme=self.connector_type,
                )
                for row in rows
            ]
            seen_tables.update(text_value(row["table_name"]) for row in rows)
            yield self._batch(assets)
            after_table = text_value(rows[-1]["table_name"])
            after_column = integer_value(rows[-1]["ordinal_position"])
