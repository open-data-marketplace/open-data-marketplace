"""Import the metadata returned by the ODBC catalog APIs for one configured DSN."""

from collections.abc import Callable, Iterator
from contextlib import closing, contextmanager
from datetime import UTC, datetime
from time import perf_counter

import pyodbc
from pydantic import JsonValue, SecretStr

from app.connectors.base import MetadataConnector
from app.connectors.egress import require_source_destination
from app.connectors.errors import (
    ConnectorAuthenticationError,
    ConnectorCancelledError,
    ConnectorConfigurationError,
    ConnectorConnectionError,
    ConnectorDiscoveryError,
    ConnectorTimeoutError,
)
from app.connectors.models import (
    ConnectionTestResult,
    ConnectorCapabilities,
    DiscoveredAsset,
    DiscoveryBatch,
    DiscoveryEnumeration,
    DiscoveryScope,
)
from app.connectors.odbc.configuration import ODBCConnectionOptions, validate_dsn
from app.connectors.odbc.mapping import identity_id, locator
from app.source_systems.schemas import SourceSystemConnectionRead


def _attribute(value: str) -> str:
    # Connection-string quoting differs across drivers, so reject attribute delimiters.
    if any(char in value for char in ";{}\x00") or value != value.strip():
        raise ConnectorConfigurationError()
    return value


class ODBCMetadataConnector(MetadataConnector):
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
        # Host stores the DSN name using the shared connection record and encrypted password.
        require_source_destination(configuration.host, configuration.port, odbc=True)
        self.dsn = validate_dsn(configuration.host)
        self.username = configuration.username
        self.password = password
        self.source = source_system_code
        self.batch_size = max(1, batch_size)
        self.timeout = connection_timeout
        self.is_cancelled = is_cancelled
        self.options = ODBCConnectionOptions.model_validate(
            configuration.connection_options_json.model_dump()
            if configuration.connection_options_json
            else {}
        )

    @property
    def connector_type(self) -> str:
        # Distinguish Generic ODBC scans from vendor-specific connectors.
        return "odbc"

    @property
    def capabilities(self) -> ConnectorCapabilities:
        # Catalog APIs include optional remarks for relations and columns.
        return ConnectorCapabilities(
            supports_connection_test=True,
            supports_catalogs=False,
            supports_schemas=True,
            supports_tables=True,
            supports_views=True,
            supports_columns=True,
            supports_primary_keys=False,
            supports_foreign_keys=False,
            supports_indexes=False,
            supports_comments=True,
            supports_row_count=False,
            supports_incremental_scan=False,
        )

    @contextmanager
    def _connect(self) -> Iterator[pyodbc.Connection]:
        # Report fixed diagnostics because driver messages can include connection attributes.
        try:
            connection = pyodbc.connect(
                f"DSN={self.dsn};UID={_attribute(self.username)};PWD={_attribute(self.password.get_secret_value())}",
                timeout=self.timeout,
                autocommit=True,
            )
        except pyodbc.Error as error:
            state = error.args[0] if error.args else None
            if state == "28000":
                raise ConnectorAuthenticationError() from None
            if state in ("HYT00", "HYT01"):
                raise ConnectorTimeoutError() from None
            if state in ("IM002", "IM003"):
                raise ConnectorConfigurationError() from None
            raise ConnectorConnectionError() from None
        with closing(connection):
            yield connection

    def test_connection(self) -> ConnectionTestResult:
        # Verify the DSN and credential before the worker requests any catalog metadata.
        started = perf_counter()
        with self._connect():
            return ConnectionTestResult(
                success=True,
                checked_at=datetime.now(UTC).replace(tzinfo=None),
                latency_ms=(perf_counter() - started) * 1000,
                sanitized_message="ODBC connection succeeded",
            )

    def _asset(
        self,
        kind: str,
        name: str,
        parts: tuple[str, ...],
        parent: DiscoveredAsset | None = None,
        *,
        attributes: dict[str, JsonValue] | None = None,
        remarks: str | None = None,
    ) -> DiscoveredAsset:
        # Use the same exact locator for identity, containment and repeat scans.
        qualified_name = locator(self.source, *parts)
        # Empty driver remarks are unavailable text; never persist the active connection password.
        description = {}
        if isinstance(remarks, str) and remarks.strip():
            secret = self.password.get_secret_value()
            description["description"] = (
                remarks.replace(secret, "[redacted]") if secret else remarks
            )
        return DiscoveredAsset(
            asset_type_code=kind,
            external_id=identity_id(qualified_name),
            external_qualified_name=qualified_name,
            name=name,
            **description,
            attributes=attributes or {},
            parent_external_qualified_name=parent.external_qualified_name
            if parent
            else None,
        )

    def _check_cancelled(self) -> None:
        # Stop collecting metadata when the shared worker revokes the scan.
        if self.is_cancelled and self.is_cancelled():
            raise ConnectorCancelledError()

    def _assets(
        self, connection: pyodbc.Connection, scope: DiscoveryScope
    ) -> Iterator[DiscoveredAsset]:
        # Read the driver's default inventory and remember only eligible column parents.
        database_name = connection.getinfo(pyodbc.SQL_DATABASE_NAME) or self.dsn
        containers: dict[tuple[str, ...], DiscoveredAsset] = {}
        relations: dict[
            tuple[str, str, str], tuple[DiscoveredAsset, tuple[str, ...]]
        ] = {}
        excluded: set[tuple[str, ...]] = set()
        with closing(connection.cursor()) as cursor:
            for row in cursor.tables():
                self._check_cancelled()
                kind = str(row[3]).lower()
                if not (
                    (kind == "table" and scope.include_tables)
                    or (kind == "view" and scope.include_views)
                ):
                    continue
                database, schema, name = (
                    str(row[0] or database_name),
                    str(row[1] or ""),
                    str(row[2]),
                )
                if (
                    (scope.databases is not None and database not in scope.databases)
                    or (scope.catalogs is not None and database not in scope.catalogs)
                    or (scope.schemas is not None and schema not in scope.schemas)
                    or (self.options.schemas and schema not in self.options.schemas)
                ):
                    continue
                # Emit each parent before its children, respecting the worker's scan policy.
                parts = (database,)
                parent = containers.get(parts)
                if parent is None:
                    parent = containers[parts] = self._asset(
                        "database", database, parts
                    )
                    yield parent
                    if not self.container_allowed(parent):
                        excluded.add(parts)
                if parts in excluded:
                    continue
                if schema:
                    parts += ("schema", schema)
                    namespace = containers.get(parts)
                    if namespace is None:
                        namespace = containers[parts] = self._asset(
                            "schema", schema, parts, parent
                        )
                        yield namespace
                        if not self.container_allowed(namespace):
                            excluded.add(parts)
                    if parts in excluded:
                        continue
                    parent = namespace
                key = (database, schema, name)
                if key in relations:
                    if relations[key][0].asset_type_code != kind:
                        raise ConnectorDiscoveryError()
                    continue
                parts += (kind, name)
                asset = self._asset(kind, name, parts, parent, remarks=row[4])
                relations[key] = (asset, parts)
                yield asset

            if not scope.include_columns or not relations:
                return

            # Join catalog rows by exact identifiers rather than treating object names as ODBC search patterns.
            for row in cursor.columns():
                self._check_cancelled()
                found = relations.get(
                    (str(row[0] or database_name), str(row[1] or ""), str(row[2]))
                )
                if found is None:
                    continue
                relation, parts = found
                name = str(row[3])
                attributes: dict[str, JsonValue] = {}
                if row[5]:
                    attributes["data_type"] = str(row[5])
                if row[16] is not None:
                    attributes["ordinal_position"] = int(row[16])
                yield self._asset(
                    "column",
                    name,
                    (*parts, "column", name),
                    relation,
                    attributes=attributes,
                    remarks=row[11],
                )

    def discover(self, scope: DiscoveryScope) -> Iterator[DiscoveryBatch]:
        # Commit bounded batches through the shared worker without authorizing missing detection.
        assets: list[DiscoveredAsset] = []
        boundaries: list[DiscoveryEnumeration] = []
        self._check_cancelled()
        try:
            with self._connect() as connection:
                try:
                    connection.timeout = self.timeout
                except pyodbc.Error as error:
                    # Some drivers require a statement timeout in the DSN or database role.
                    if not error.args or error.args[0] not in {
                        "HY092",
                        "HYC00",
                        "IM001",
                    }:
                        raise
                for asset in self._assets(connection, scope):
                    assets.append(asset)
                    if asset.asset_type_code == "database":
                        # A successful catalog call does not prove complete visibility.
                        boundaries.append(
                            DiscoveryEnumeration(
                                container_identity=asset.external_qualified_name,
                                asset_type_codes=("schema", "table", "view", "column"),
                                status="limited",
                                diagnostic="visibility_unverified",
                            )
                        )
                    if len(assets) >= self.batch_size:
                        yield DiscoveryBatch(assets=tuple(assets), is_complete=False)
                        assets.clear()
        except pyodbc.Error:
            raise ConnectorDiscoveryError() from None
        # An empty listing also fails to establish visibility of the requested inventory.
        if not boundaries:
            boundaries.append(
                DiscoveryEnumeration(
                    status="limited", diagnostic="visibility_unverified"
                )
            )
        yield DiscoveryBatch(
            assets=tuple(assets), enumerations=tuple(boundaries), is_complete=True
        )
