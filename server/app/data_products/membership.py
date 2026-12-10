"""Acquire the live Family claim boundary before changing memberships."""

from collections.abc import Sequence

from fastapi import HTTPException
from sqlalchemy import delete, or_, select
from sqlalchemy.orm import Session

from app.assets.model import Asset
from app.data_products.declaration_errors import declaration_error
from app.data_products.model import DataProduct, DataProductAsset
from app.data_products.okf_assets import lock_claims, require_bundles
from app.data_products.status import has_publication_history
from app.source_systems.model import SourceSystem

REMOVAL_FORBIDDEN_CODE = "published_product_asset_removal_forbidden"
REMOVAL_FORBIDDEN_REASON = "Assets cannot be removed after publication because data use contracts may depend on them."
SELECTABLE_ASSET_TYPE = "table"


def require_asset_domain(
    db: Session,
    domain_id: int,
    assets: Sequence[Asset],
    *,
    path: str = "/exposed_asset_ids",
) -> None:
    """Keep exposed Assets in the Product's exact Data Domain, regardless of publisher authority."""
    if not assets:
        return
    # Lock current Source System governance so cached relationships cannot authorize stale assignments.
    source_ids = {
        asset.source_system_id for asset in assets if asset.source_system_id is not None
    }
    sources = {
        source.id: source
        for source in db.scalars(
            select(SourceSystem)
            .where(SourceSystem.id.in_(source_ids))
            .order_by(SourceSystem.id)
            .with_for_update(of=SourceSystem)
            .execution_options(populate_existing=True)
        )
    }
    if any(
        asset.source_system_id is None
        or sources.get(asset.source_system_id) is None
        or asset.resolve_domain_id(sources.get(asset.source_system_id)) != domain_id
        for asset in assets
    ):
        raise declaration_error(
            "Data Assets must belong to the same Data Domain as the Data Product",
            "ASSET_DOMAIN",
            path,
        )


def require_selectable_asset(asset: Asset) -> None:
    # Product membership accepts new tables while existing links retain their history.
    if not asset.scan_eligible or asset.marketplace_retired_at is not None:
        raise HTTPException(422, "Excluded Assets cannot be added to a Data Product")
    if asset.asset_type.code != SELECTABLE_ASSET_TYPE:
        raise HTTPException(
            422,
            "Only table Assets can be added to a Data Product",
        )


def require_asset_removal_allowed(db: Session, product: DataProduct) -> None:
    # Publication history protects dependencies even without a current consumer Contract.
    if has_publication_history(product, db):
        raise declaration_error(
            REMOVAL_FORBIDDEN_REASON,
            REMOVAL_FORBIDDEN_CODE,
            "/exposed_asset_ids",
            status=409,
        )


def require_membership_retention(
    db: Session, product: DataProduct, desired: Sequence[int]
) -> None:
    # Coordinators hold the Product lock so publication and removal cannot pass stale checks.
    existing = set(
        db.scalars(
            select(DataProductAsset.asset_id)
            .where(DataProductAsset.data_product_id == product.id)
            .with_for_update()
        )
    )
    if existing - set(desired):
        require_asset_removal_allowed(db, product)


def lock_membership_assets(
    db: Session,
    *,
    family_ids: Sequence[int] = (),
    asset_ids: Sequence[int] = (),
) -> list[Asset]:
    # Claims identify every current membership, including changes newer than a transaction's read snapshot.
    if not family_ids and not asset_ids:
        return []
    return list(
        db.scalars(
            select(Asset)
            .where(
                or_(
                    Asset.product_family_id.in_(family_ids),
                    Asset.id.in_(asset_ids),
                )
            )
            .order_by(Asset.id)
            .with_for_update(of=Asset)
            .execution_options(populate_existing=True)
        )
    )


def stage_memberships(
    db: Session, product: DataProduct, asset_ids: Sequence[int], *, replace: bool
) -> None:
    # Coordinating services authorize the operation; this boundary protects every staged live claim.
    # Imports and replacements use the same Product lock as first publication and direct unlink.
    db.flush()
    db.refresh(product, with_for_update=True)
    if replace:
        require_membership_retention(db, product, asset_ids)
    unstructured = product.data_format == "unstructured"
    if unstructured:
        lock_claims(db)
    desired = set(asset_ids)
    assets = lock_membership_assets(
        db, family_ids=[product.family_id], asset_ids=sorted(desired)
    )
    available = {asset.id: asset for asset in assets}
    for asset_id in sorted(desired):
        asset = available.get(asset_id)
        if asset is None:
            raise HTTPException(404, "Asset not found")
        if asset.product_family_id not in (None, product.family_id):
            raise HTTPException(409, "Asset belongs to another Product family")
    # Validate every requested membership, including retained links on an idempotent retry.
    require_asset_domain(
        db, product.domain_id, [available[asset_id] for asset_id in sorted(desired)]
    )
    if unstructured:
        require_bundles(db, desired, product.family_id)
    else:
        for asset in available.values():
            if asset.asset_type.code in ("volume", "directory", "file"):
                require_selectable_asset(asset)
    existing = set(
        db.scalars(
            select(DataProductAsset.asset_id)
            .where(DataProductAsset.data_product_id == product.id)
            .with_for_update()
        )
    )
    # Check all new outputs before modifying any memberships.
    additions = sorted(desired - existing)
    if not unstructured:
        for asset_id in additions:
            require_selectable_asset(available[asset_id])
    if replace:
        db.execute(
            delete(DataProductAsset).where(
                DataProductAsset.data_product_id == product.id,
                DataProductAsset.asset_id.not_in(desired),
            )
        )
    for asset_id in additions:
        db.add(
            DataProductAsset(
                data_product_id=product.id,
                asset_id=asset_id,
                family_id=product.family_id,
            )
        )
    db.flush()
