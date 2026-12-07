"""Additional application boundaries preserve ordinary source-managed reconciliation."""

from sqlalchemy import or_, select
from sqlalchemy.orm import Session

from app.assets.model import Asset
from app.connectors.models import (
    DiscoveredAsset,
    DiscoveryEnumeration,
    complete_column_population,
)
from app.external_applications.scan_service import (
    ScanAuthorizationLost,
    execution_receipt,
    finish_receipt,
)
from app.source_systems.model import SourceSystemSyncRun
from app.source_systems.scan_model import DiscoveredContainer


def observation(
    db: Session, run_id: int, item: DiscoveredAsset, existing: Asset | None = None
) -> None:
    # Provider-ID matches must not move or retype an Asset retained in a different catalog.
    receipt = execution_receipt(db, run_id)
    if receipt is None:
        return
    root = receipt.qualified_name
    if (
        item.external_qualified_name != root
        and not item.external_qualified_name.startswith(root + "/")
    ):
        raise ScanAuthorizationLost()
    if existing is not None and (
        existing.source_system_id != receipt.source_system_id
        or not (
            existing.external_qualified_name == root
            or (existing.external_qualified_name or "").startswith(root + "/")
        )
        or (
            existing.data_domain_id is not None
            and existing.data_domain_id != receipt.original_domain_id
        )
        or existing.assignment_mode in {"enterprise_shared", "unassigned"}
    ):
        raise ScanAuthorizationLost()
    if item.asset_type_code == "catalog":
        if (
            item.external_qualified_name != root
            or item.external_id != receipt.provider_identity
        ):
            raise ScanAuthorizationLost()
        receipt.target_observed = True
    receipt.metadata_outcome = "running"


def prior_parent(db: Session, run_id: int, parent: Asset) -> None:
    # Replacing stale containment may not modify an edge owned by another catalog's retained population.
    receipt = execution_receipt(db, run_id)
    if receipt is not None and not (
        parent.external_qualified_name == receipt.qualified_name
        or (parent.external_qualified_name or "").startswith(
            receipt.qualified_name + "/"
        )
    ):
        raise ScanAuthorizationLost()


def require_target(db: Session, run_id: int) -> None:
    # Successful exhaustion of a filtered provider listing does not prove the selected catalog existed.
    receipt = execution_receipt(db, run_id)
    if receipt is not None and not receipt.target_observed:
        raise ScanAuthorizationLost()


def finalize(
    db: Session,
    run: SourceSystemSyncRun,
    complete: bool,
    warning: bool,
    enumerations: list[DiscoveryEnumeration],
) -> None:
    # Persist the metadata assessment with authoritative scanner receipts, independently of lineage status.
    receipt = execution_receipt(db, run.id)
    if receipt is None:
        return
    from app.unity_catalog.sync.staging_model import StagedDiscovery

    state = db.get(StagedDiscovery, run.id)
    if state is not None and state.finalization:
        # Current-generation bounded coverage is already reconciled; an indexed veto avoids loading a whole catalog.
        failed = db.scalar(
            select(DiscoveredContainer.id)
            .where(
                DiscoveredContainer.source_system_id == receipt.source_system_id,
                DiscoveredContainer.discovery_run_id == run.id,
                DiscoveredContainer.kind.in_(("table", "view")),
                DiscoveredContainer.qualified_name.startswith(
                    receipt.qualified_name + "/", autoescape=True
                ),
                or_(
                    DiscoveredContainer.enumeration_complete.is_(False),
                    DiscoveredContainer.imported_asset_id.is_(None),
                ),
            )
            .limit(1)
        )
        inventory_complete = (
            bool(state.finalization.get("coverage_completed")) and failed is None
        )
    else:
        inventory = list(
            db.scalars(
                select(DiscoveredContainer).where(
                    DiscoveredContainer.source_system_id == receipt.source_system_id,
                    DiscoveredContainer.discovery_run_id == run.id,
                    DiscoveredContainer.kind.in_(("table", "view")),
                    DiscoveredContainer.qualified_name.startswith(
                        receipt.qualified_name + "/", autoescape=True
                    ),
                )
            )
        )
        inventory_complete = all(
            item.enumeration_complete
            and item.imported_asset_id is not None
            and complete_column_population(item.qualified_name, enumerations)
            for item in inventory
        )
    population_complete = (
        complete
        and not warning
        and not run.domain_conflicts
        and receipt.target_observed
        and all(
            item.status in {"complete", "excluded", "not_requested"}
            for item in enumerations
        )
        and any(
            item.container_identity == receipt.qualified_name
            and "schema" in item.asset_type_codes
            and item.status == "complete"
            for item in enumerations
        )
        and inventory_complete
    )
    finish_receipt(db, run, complete=population_complete)
