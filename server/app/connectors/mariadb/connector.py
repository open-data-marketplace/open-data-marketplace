"""MariaDB dictionary adaptation over the existing MySQL connection and paging lifecycle."""

import re
from collections.abc import Iterator
from typing import cast

from pydantic import JsonValue
from sqlalchemy import text
from sqlalchemy.engine import Connection

from app.connectors.errors import (
    ConnectorConfigurationError,
    ConnectorError,
    ConnectorErrorCode,
)
from app.connectors.lineage import LineageFile, LineageProvider
from app.connectors.mariadb import queries
from app.connectors.models import (
    ConnectorCapabilities,
    DiscoveredAsset,
    DiscoveredRelationship,
    DiscoveryBatch,
    DiscoveryEnumeration,
    DiscoveryScope,
)
from app.connectors.mysql.connector import (
    MYSQL_CAPABILITIES,
    MySQLMetadataConnector,
    _rows,
)
from app.connectors.mysql.mapping import qualified_name, safe_value, text_value


class MariaDBCertificateError(ConnectorConfigurationError):
    error_code: ConnectorErrorCode = "certificate_validation_failed"
    user_message = "MariaDB TLS verification failed; check the certificate, CA path and server hostname"


class MariaDBDatabaseError(ConnectorConfigurationError):
    error_code: ConnectorErrorCode = "database_not_found"
    user_message = (
        "The MariaDB database is unavailable or is not granted to this account"
    )


class MariaDBMetadataConnector(MySQLMetadataConnector):
    def lineage_provider(
        self, fixture: "LineageFile | None" = None
    ) -> "LineageProvider":
        # MariaDB does not inherit MySQL's VIEW_TABLE_USAGE catalog merely because its wire protocol is compatible.
        from app.connectors.lineage import UnsupportedLineageProvider
        from app.connectors.mariadb.lineage import capability

        return UnsupportedLineageProvider(capability())

    # The wire protocol, safe URL construction, credential handling, bounded paging and cleanup remain shared.
    base_table_types = ("BASE TABLE", "SYSTEM VERSIONED")
    table_query = queries.TABLES
    index_query = queries.INDEXES

    @property
    def connector_type(self) -> str:
        # Explicit registration prevents MariaDB being misreported as MySQL.
        return "mariadb"

    @property
    def capabilities(self) -> ConnectorCapabilities:
        # Native dictionary statistics are not business-record counts or lineage.
        return MYSQL_CAPABILITIES.model_copy(update={"supports_row_count": False})

    def _check_source(self, connection: Connection) -> str:
        # Require a known MariaDB dictionary generation; a compatible MySQL server is still the wrong source type.
        version = connection.scalar(text("SELECT VERSION()"))
        match = re.search(
            r"(\d+)\.(\d+)\.(\d+)-MariaDB",
            version if isinstance(version, str) else "",
            re.IGNORECASE,
        )
        if match is None or tuple(int(part) for part in match.groups()) < (10, 6, 0):
            raise ConnectorConfigurationError()
        if self._configuration.ssl_mode not in {"disabled", "preferred"}:
            cipher = connection.execute(
                text("SHOW SESSION STATUS LIKE 'Ssl_cipher'")
            ).one()
            if not cipher[1]:
                raise MariaDBCertificateError()
        database = self._configuration.database_name
        if not database or not connection.scalar(
            text(
                "SELECT SCHEMA_NAME FROM information_schema.SCHEMATA WHERE BINARY SCHEMA_NAME=BINARY :database"
            ),
            {"database": database},
        ):
            raise MariaDBDatabaseError()
        return ".".join(match.groups()) + "-MariaDB"

    def _error(self, error: Exception, *, connecting: bool = False) -> ConnectorError:
        # Inspect only driver codes, never echo raw messages that can contain addresses or credentials.
        code = getattr(getattr(error, "orig", error), "errno", None)
        if code == 2026:
            return MariaDBCertificateError()
        if code == 1049:
            return MariaDBDatabaseError()
        return super()._error(error, connecting=connecting)

    def _normalize_asset(self, asset: DiscoveredAsset) -> DiscoveredAsset:
        # Native types stay native: unsigned, ENUM, SET, LONGTEXT JSON aliases and TINYINT(1) are never guessed.
        metadata = dict(asset.metadata_json or {})
        if asset.asset_type_code == "column":
            extra = str(metadata.get("extra") or "").lower()
            metadata["is_auto_increment"] = "auto_increment" in extra.split()
            metadata["is_generated"] = "generated" in extra.split()
        comment = metadata.get(
            "column_comment" if asset.asset_type_code == "column" else "table_comment"
        )
        updates: dict[str, object] = {"metadata_json": metadata}
        # Empty/unavailable comments cannot establish authority to clear existing curated descriptions.
        if (
            asset.asset_type_code in {"table", "column"}
            and isinstance(comment, str)
            and comment
        ):
            updates["description"] = comment
        return asset.model_copy(update=updates)

    def _page_metadata(
        self, connection: Connection, params: dict[str, object]
    ) -> dict[str, dict[str, JsonValue]]:
        # Composite unique keys and JSON/check semantics are metadata evidence, not inferred data types.
        result: dict[str, dict[str, JsonValue]] = {}
        keys: dict[tuple[str, str], list[JsonValue]] = {}
        for row in _rows(connection, queries.UNIQUE, params):
            table, name = text_value(row["table_name"]), text_value(row["name"])
            columns = keys.setdefault((table, name), [])
            columns.append(safe_value(row["column_name"], self._password))
        for (table, name), columns in keys.items():
            entries = result.setdefault(table, {"unique_constraints": []})[
                "unique_constraints"
            ]
            cast(list[JsonValue], entries).append({"name": name, "columns": columns})
        for row in _rows(connection, queries.CHECKS, params):
            entries = result.setdefault(text_value(row["table_name"]), {}).setdefault(
                "check_constraints", []
            )
            cast(list[JsonValue], entries).append(
                {
                    key: safe_value(row[key], self._password)
                    for key in ("name", "expression", "level")
                }
            )
        return result

    def discover(self, scope: DiscoveryScope) -> Iterator[DiscoveryBatch]:
        # Structural FK edges are emitted only after both existing scan-scope endpoints were discovered.
        observed: dict[str, DiscoveredAsset] = {}
        for batch in super().discover(scope):
            for asset in batch.assets:
                # Retain only relationship endpoints, not every column from a potentially large database.
                if asset.asset_type_code in {
                    "database",
                    "table",
                    "view",
                } and self.container_allowed(asset):
                    observed[asset.external_qualified_name] = asset
            if not batch.is_complete:
                yield batch
                continue
            if self._cancelled():
                yield DiscoveryBatch(
                    warnings=("Discovery cancelled",), is_complete=False
                )
                return
            edges: dict[tuple[str, str], list[JsonValue]] = {}
            for name, asset in observed.items():
                if asset.asset_type_code != "table":
                    continue
                keys = (asset.metadata_json or {}).get("foreign_keys", [])
                for key in keys if isinstance(keys, list) else []:
                    if not isinstance(key, dict):
                        continue
                    target = qualified_name(
                        self._source_system_code,
                        str(key["referenced_database"]),
                        str(key["referenced_table"]),
                        scheme=self.connector_type,
                    )
                    if target in observed:
                        edges.setdefault((name, target), []).append(key)
            if scope.include_relationships:
                for offset in range(0, len(edges), self._batch_size):
                    selected = list(edges.items())[offset : offset + self._batch_size]
                    yield DiscoveryBatch(
                        relationships=tuple(
                            DiscoveredRelationship(
                                relationship_type_code="foreign_key",
                                source_external_qualified_name=source,
                                target_external_qualified_name=target,
                                metadata_json={"foreign_keys": keys},
                            )
                            for (source, target), keys in selected
                        ),
                        is_complete=False,
                    )
            # A failed/cancelled generator never reaches this certificate; excluded roots remain uncertified.
            yield DiscoveryBatch(
                enumerations=tuple(
                    DiscoveryEnumeration(
                        container_identity=name,
                        asset_type_codes=tuple(
                            code
                            for code, include in (
                                ("table", scope.include_tables),
                                ("view", scope.include_views),
                                (
                                    "column",
                                    scope.include_columns
                                    and (scope.include_tables or scope.include_views),
                                ),
                            )
                            if include
                        ),
                        status="complete",
                    )
                    for name, asset in observed.items()
                    if asset.asset_type_code == "database"
                    and self.container_allowed(asset)
                ),
                is_complete=True,
            )
