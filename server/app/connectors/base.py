"""Synchronous, connector-neutral technical metadata discovery interface."""

from abc import ABC, abstractmethod
from collections.abc import Callable, Iterator, Mapping
from datetime import datetime
from typing import TYPE_CHECKING

from pydantic import JsonValue

from app.connectors.lineage import LineageFile, LineageProvider
from app.connectors.models import (
    ConnectionTestResult,
    ConnectorCapabilities,
    DiscoveredAsset,
    DiscoveryBatch,
    DiscoveryScope,
)

if TYPE_CHECKING:
    from sqlalchemy.orm import Session

    from app.assets.model import Asset, AssetType
    from app.connectors.models import DiscoveryEnumeration


class SyncPolicy(ABC):
    """Connector-owned identity and scope rules used by generic reconciliation."""

    @property
    def observed_parents_must_be_discovered(self) -> bool:
        # Legacy locators retain their existing parent lookup contract.
        return False

    @property
    def replace_owned_containment(self) -> bool:
        # Adapters opt in only when provider identities prove that a physical object moved.
        return False

    def lineage_identity_observed(self, asset: "Asset", seen_at: datetime) -> bool:
        # Ordinary connectors permit existing eligible endpoints even when unchanged during this scan.
        return True

    def identity_base(
        self, item: DiscoveredAsset, external_id: str | None
    ) -> str | None:
        # The persisted provenance token follows the adapter's identity convention.
        return item.external_id

    def match_asset(
        self,
        db: "Session",
        source_id: int,
        run_id: int,
        item: DiscoveredAsset,
        parent: "Asset | None",
        asset_type: "AssetType",
    ) -> tuple["Asset | None", str | None]:
        # Locator-based connectors keep compatibility; stable-ID adapters may prohibit adoption by name.
        from sqlalchemy import select

        from app.assets import source_sync_service as sync
        from app.assets.model import Asset

        _, external_id = self.identity(item)
        existing = sync.find_asset_by_source_identity(
            db,
            source_id,
            external_id=external_id,
            external_qualified_name=item.external_qualified_name,
        )
        if existing is None and not self.strict_provider_identity:
            existing = db.scalars(
                select(Asset)
                .where(
                    Asset.source_system_id == source_id,
                    Asset.external_qualified_name.collate("C")
                    == item.external_qualified_name,
                )
                .execution_options(include_excluded_assets=True)
            ).one_or_none()
            if existing is not None:
                external_id = existing.external_id
        return existing, external_id

    def missing_boundaries(
        self,
        db: "Session",
        source_id: int,
        run_id: int,
        enumerations: list["DiscoveryEnumeration"],
        scope_roots: set[str],
    ) -> tuple[set[str], set[str], bool]:
        # Ordinary database adapters reconcile only their reported completed scopes.
        return scope_roots, set(), False

    @property
    def strict_provider_identity(self) -> bool:
        # Locator-only connectors keep compatibility; stable-ID adapters prohibit adoption by a reused name.
        return False

    @property
    def managed_field_ownership(self) -> bool:
        # Older connectors retain their update contracts until their adapter explicitly opts in.
        return False

    @property
    @abstractmethod
    def included_types(self) -> list[str]: ...

    @property
    @abstractmethod
    def asset_order(self) -> Mapping[str, int]: ...

    @abstractmethod
    def identity(self, item: DiscoveredAsset) -> tuple[str, str | None]:
        """Validate scope/shape and return its root namespace and persistent ID."""

    @abstractmethod
    def scope_root(self, qualified_name: str) -> str:
        """Return the top-level source namespace that owns this identity."""

    @property
    @abstractmethod
    def root_asset_type(self) -> str: ...

    @property
    @abstractmethod
    def root_scope_name(self) -> str: ...

    @abstractmethod
    def container(self, item: DiscoveredAsset) -> str | None: ...

    @abstractmethod
    def roots(self, scope_roots: set[str]) -> list[str]: ...

    @abstractmethod
    def includes_missing(
        self,
        asset_type_code: str,
        external_qualified_name: str,
        ownership: dict[str, JsonValue],
        scope_roots: set[str],
    ) -> bool: ...


class MetadataConnector(ABC):
    def close(self) -> None:
        # Connectors without persistent resources retain their existing execution behavior.
        return None

    def lineage_provider(self, fixture: LineageFile | None = None) -> LineageProvider:
        # Optional collection must remain backwards compatible with metadata-only connectors.
        from app.connectors.lineage import UnsupportedLineageProvider

        return UnsupportedLineageProvider()

    # Workers install a policy gate before discovery; connectors consult it before enumerating children.
    container_filter: Callable[[DiscoveredAsset], bool] | None = None
    # Live import runs request work totals; previews and standalone reads retain their existing query path.
    report_work = False

    def container_allowed(self, item: DiscoveredAsset) -> bool:
        # Name-only inventory still reports excluded containers without probing their children.
        return self.container_filter is None or self.container_filter(item)

    @property
    @abstractmethod
    def connector_type(self) -> str:
        """Stable lowercase connector code, such as `mysql`."""

    @property
    @abstractmethod
    def capabilities(self) -> ConnectorCapabilities:
        """Metadata features this connector can discover."""

    @abstractmethod
    def test_connection(self) -> ConnectionTestResult:
        """Check source reachability and return only a sanitized result."""

    def discover_catalogs(self) -> Iterator[DiscoveredAsset]:
        """Optional names-only catalogue listing; connectors opt in without importing assets."""
        from app.connectors.errors import ConnectorConfigurationError

        raise ConnectorConfigurationError()

    def preview_scope(self) -> Iterator[DiscoveryBatch]:
        """Optional read-only namespace totals; adapters must not import assets or collect columns."""
        from app.connectors.errors import ConnectorConfigurationError

        raise ConnectorConfigurationError()

    @abstractmethod
    def discover(self, scope: DiscoveryScope) -> Iterator[DiscoveryBatch]:
        """Yield bounded normalized batches; do not materialize an entire scan."""
