"""Stable source identities and conservative reconciliation for sampled fields."""

from collections.abc import Mapping
from dataclasses import dataclass
from hashlib import sha256
from urllib.parse import quote, unquote, urlsplit

from pydantic import JsonValue

from app.connectors.base import SyncPolicy
from app.connectors.errors import ConnectorDiscoveryError
from app.connectors.models import DiscoveredAsset, DiscoveryScope
from app.connectors.mongodb.structure import Path, canonical


def qualified_name(source: str, *parts: str) -> str:
    # Original names are encoded independently; literal dots and slashes never become hierarchy separators.
    return "mongodb://" + "/".join(quote(part, safe="") for part in (source, *parts))


def field_key(path: Path) -> str:
    # Canonical paths, never sample values, types, order or array positions, determine a field's locator.
    return sha256(canonical(path).encode()).hexdigest()


def stable_id(source: str, kind: str, identity: str) -> str:
    # Provider UUIDs are meaningful only within their source namespace; views use explicit locator fallback.
    return (
        "mongo:" + kind + ":" + sha256((source + "|" + identity).encode()).hexdigest()
    )


@dataclass(frozen=True)
class MongoDBSyncPolicy(SyncPolicy):
    source_system_code: str
    scope: DiscoveryScope
    options: dict[str, JsonValue]

    @property
    def strict_provider_identity(self) -> bool:
        # Recreated collections with new UUIDs cannot adopt the former collection's governance by name.
        return True

    @property
    def managed_field_ownership(self) -> bool:
        # Validator descriptions remain subordinate to stewardship and other human-owned metadata.
        return True

    @property
    def included_types(self) -> list[str]:
        # Document datasets and fields are distinct from relational tables and columns.
        return (
            ["database"]
            + (["collection"] if self.scope.include_collections else [])
            + (["view"] if self.scope.include_views else [])
            + (["field"] if self.scope.include_fields else [])
        )

    @property
    def asset_order(self) -> Mapping[str, int]:
        # All field endpoints exist before parent-field navigation edges are persisted.
        return {"database": 0, "collection": 1, "view": 1, "field": 2}

    @property
    def root_asset_type(self) -> str:
        # MongoDB has one real database root, without an artificial Schema.
        return "database"

    @property
    def root_scope_name(self) -> str:
        # Shared scan requests can narrow the configured database but cannot escape it.
        return "databases"

    def _parts(self, name: str) -> list[str]:
        # Reject noncanonical/foreign locators before they can participate in identity or missing matching.
        parsed = urlsplit(name)
        parts = [unquote(p) for p in parsed.path.strip("/").split("/")]
        if (
            parsed.scheme != "mongodb"
            or parsed.netloc != self.source_system_code
            or parsed.query
            or parsed.fragment
            or not all(parts)
            or qualified_name(self.source_system_code, *parts) != name
        ):
            raise ConnectorDiscoveryError()
        if self.scope.databases is not None and parts[0] not in self.scope.databases:
            raise ConnectorDiscoveryError()
        selected = self.options.get("collections")
        if (
            len(parts) > 1
            and isinstance(selected, list)
            and selected
            and parts[1] not in selected
        ):
            raise ConnectorDiscoveryError()
        return parts

    def identity(self, item: DiscoveredAsset) -> tuple[str, str]:
        # Stable UUID-derived external IDs permit provider-supported collection renames and safe replacements.
        parts = self._parts(item.external_qualified_name)
        if item.asset_type_code not in self.included_types or not item.external_id:
            raise ConnectorDiscoveryError()
        return parts[0], item.external_id

    def scope_root(self, name: str) -> str:
        # The source database is always the reconciliation root.
        return self._parts(name)[0]

    def container(self, item: DiscoveredAsset) -> str | None:
        # Every Field has a direct dataset membership independent of its optional nested parent.
        return item.parent_external_qualified_name

    def roots(self, scope_roots: set[str]) -> list[str]:
        # Database roots are canonical and source scoped.
        return [
            qualified_name(self.source_system_code, name)
            for name in sorted(scope_roots)
        ]

    def includes_missing(
        self,
        asset_type_code: str,
        external_qualified_name: str,
        ownership: dict[str, JsonValue],
        scope_roots: set[str],
    ) -> bool:
        # Samples and partial validators never prove field removal; only completely enumerated datasets reconcile.
        try:
            root = self.scope_root(external_qualified_name)
        except ConnectorDiscoveryError:
            return False
        return (
            asset_type_code in {"collection", "view"}
            and ownership.get("connector_type") == "mongodb"
            and root in scope_roots
        )
