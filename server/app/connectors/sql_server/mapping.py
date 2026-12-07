"""SQL Server namespace validation and replacement-safe source identities."""

from collections.abc import Mapping
from dataclasses import dataclass
from hashlib import sha256
from urllib.parse import quote, unquote, urlsplit

from pydantic import JsonValue

from app.connectors.base import SyncPolicy
from app.connectors.errors import ConnectorDiscoveryError
from app.connectors.models import DiscoveredAsset, DiscoveryScope


def qualified_name(source: str, *parts: str) -> str:
    # Percent-encode each name separately so dots, slashes and quoted names never collapse namespaces.
    return "mssql://" + "/".join(quote(p, safe="") for p in (source, *parts))


def external_id(
    database: str, kind: str, oid: int, creation: str = "", position: int | None = None
) -> str:
    # Object ID plus creation time distinguishes replacements; column IDs survive ordinary renames.
    namespace = sha256(database.encode()).hexdigest()[:16]
    generation = sha256(creation.encode()).hexdigest()[:16] if creation else "namespace"
    return f"mssql:{namespace}:{kind}:{oid}:{generation}" + (
        f":{position}" if position is not None else ""
    )


@dataclass(frozen=True)
class SQLServerSyncPolicy(SyncPolicy):
    source_system_code: str
    scope: DiscoveryScope
    options: dict[str, JsonValue]

    @property
    def strict_provider_identity(self) -> bool:
        # A different SQLServer OID at the same locator is a distinct discovered identity.
        return True

    @property
    def managed_field_ownership(self) -> bool:
        # Provider comment refreshes must respect later steward overrides.
        return True

    @property
    def included_types(self) -> list[str]:
        # Containers remain first-class Assets even for a names-only inventory job.
        return (
            ["database", "schema"]
            + (["table"] if self.scope.include_tables else [])
            + (["view"] if self.scope.include_views else [])
            + (
                ["column"]
                if self.scope.include_columns
                and (self.scope.include_tables or self.scope.include_views)
                else []
            )
        )

    @property
    def asset_order(self) -> Mapping[str, int]:
        # Persist all relation endpoints before any cross-schema foreign-key relationships.
        return {"database": 0, "schema": 1, "table": 2, "view": 2, "column": 3}

    def _parts(self, name: str) -> list[str]:
        # Reject foreign source namespaces and non-canonical encodings before identity matching.
        url = urlsplit(name)
        parts = [unquote(p) for p in url.path.removeprefix("/").split("/")]
        if (
            url.scheme != "mssql"
            or url.netloc != self.source_system_code
            or url.query
            or url.fragment
            or not all(parts)
            or qualified_name(self.source_system_code, *parts) != name
        ):
            raise ConnectorDiscoveryError()
        if self.scope.databases is not None and parts[0] not in self.scope.databases:
            raise ConnectorDiscoveryError()
        selected = self.options.get("schemas")
        if len(parts) > 1 and (
            parts[1]
            in {
                "sys",
                "INFORMATION_SCHEMA",
                "guest",
                "db_owner",
                "db_accessadmin",
                "db_securityadmin",
                "db_ddladmin",
                "db_backupoperator",
                "db_datareader",
                "db_datawriter",
                "db_denydatareader",
                "db_denydatawriter",
            }
            or (self.scope.schemas is not None and parts[1] not in self.scope.schemas)
            or (isinstance(selected, list) and selected and parts[1] not in selected)
        ):
            raise ConnectorDiscoveryError()
        return parts

    def identity(self, item: DiscoveredAsset) -> tuple[str, str]:
        # Never fall back to an unqualified or ambiguous name for SQLServer identity.
        parts = self._parts(item.external_qualified_name)
        if (
            item.asset_type_code not in self.included_types
            or len(parts)
            != {"database": 1, "schema": 2, "table": 3, "view": 3, "column": 4}[
                item.asset_type_code
            ]
            or not item.external_id
        ):
            raise ConnectorDiscoveryError()
        return parts[0], item.external_id

    def scope_root(self, qualified_name: str) -> str:
        # The configured database is the root; schemas remain independent containment boundaries.
        return self._parts(qualified_name)[0]

    @property
    def root_asset_type(self) -> str:
        return "database"

    @property
    def root_scope_name(self) -> str:
        return "databases"

    def container(self, item: DiscoveredAsset) -> str | None:
        # Every schema/relation/column has a real parent, not a flattened database-qualified string.
        return item.parent_external_qualified_name

    def roots(self, scope_roots: set[str]) -> list[str]:
        # Missing detection is further restricted by successful enumeration evidence.
        return [
            qualified_name(self.source_system_code, root)
            for root in sorted(scope_roots)
        ]

    def includes_missing(
        self,
        asset_type_code: str,
        external_qualified_name: str,
        ownership: dict[str, JsonValue],
        scope_roots: set[str],
    ) -> bool:
        # Unselected, forbidden and incomplete schemas are never inferred to have disappeared.
        try:
            root = self.scope_root(external_qualified_name)
        except ConnectorDiscoveryError:
            return False
        if asset_type_code == "column" and not (
            (ownership.get("container_type") == "table" and self.scope.include_tables)
            or (ownership.get("container_type") == "view" and self.scope.include_views)
        ):
            return False
        return (
            ownership.get("connector_type") == "sql_server"
            and root in scope_roots
            and asset_type_code in self.included_types
        )
