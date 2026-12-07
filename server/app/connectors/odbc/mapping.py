"""Name-based ODBC Asset identities preserve the exact driver-reported namespace."""

from collections.abc import Mapping
from dataclasses import dataclass
from hashlib import sha256
from urllib.parse import unquote, urlsplit

from pydantic import JsonValue

from app.connectors.base import SyncPolicy
from app.connectors.errors import ConnectorDiscoveryError
from app.connectors.models import DiscoveredAsset, DiscoveryScope
from app.connectors.mysql.mapping import qualified_name

ASSET_ORDER = {"database": 0, "schema": 1, "table": 2, "view": 2, "column": 3}


def locator(source: str, *parts: str) -> str:
    # Structural segments distinguish objects from namespaces even when their names coincide.
    return qualified_name(source, *parts, scheme="odbc")


def identity_id(name: str) -> str:
    # Existing scans retain the same identity when the driver reports the same exact locator.
    return sha256(name.encode()).hexdigest()


@dataclass(frozen=True)
class ODBCSyncPolicy(SyncPolicy):
    source_system_code: str
    scope: DiscoveryScope
    options: dict[str, JsonValue]

    @property
    def included_types(self) -> list[str]:
        # Containers remain eligible independently of the selected relation types.
        return [
            kind
            for kind, allowed in (
                ("database", True),
                ("schema", True),
                ("table", self.scope.include_tables),
                ("view", self.scope.include_views),
                (
                    "column",
                    self.scope.include_columns
                    and (self.scope.include_tables or self.scope.include_views),
                ),
            )
            if allowed
        ]

    @property
    def asset_order(self) -> Mapping[str, int]:
        # Parents are persisted before children within each discovery batch.
        return ASSET_ORDER

    def scope_root(self, qualified_name: str) -> str:
        # Keep each discovered namespace within its registered Source system.
        parsed = urlsplit(qualified_name)
        parts = [unquote(part) for part in parsed.path.removeprefix("/").split("/")]
        if not parts[0] or locator(self.source_system_code, *parts) != qualified_name:
            raise ConnectorDiscoveryError()
        return parts[0]

    def identity(self, item: DiscoveredAsset) -> tuple[str, str]:
        # An exact locator stays stable across repeat scans.
        if item.asset_type_code not in self.included_types:
            raise ConnectorDiscoveryError()
        return self.scope_root(item.external_qualified_name), identity_id(
            item.external_qualified_name
        )

    @property
    def root_asset_type(self) -> str:
        # ODBC catalogs are represented by the existing Database Asset type.
        return "database"

    @property
    def root_scope_name(self) -> str:
        # Use the shared database scan scope contract.
        return "databases"

    def container(self, item: DiscoveredAsset) -> str | None:
        # Parent identities come from the driver namespace, including omitted schemas.
        return item.parent_external_qualified_name

    def roots(self, scope_roots: set[str]) -> list[str]:
        # The worker may record which database boundaries were encountered.
        return [locator(self.source_system_code, root) for root in sorted(scope_roots)]

    def includes_missing(
        self,
        asset_type_code: str,
        external_qualified_name: str,
        ownership: dict[str, JsonValue],
        scope_roots: set[str],
    ) -> bool:
        # ODBC cannot establish that the account's metadata visibility is exhaustive.
        return False
