"""Data Asset writes follow their Source System's canonical Application Domain."""

from fastapi import HTTPException
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.application_domains.scope import asset_metadata_domain_ids
from app.assets.model import Asset
from app.authorization import policy
from app.authorization.principal import Principal
from app.source_systems.model import SourceSystem


def writable_source_ids(db: Session, actor: Principal) -> set[int] | None:
    # Administrators retain global maintenance rights; null domains never grant custody.
    if policy.is_admin(actor):
        return None
    domains = asset_metadata_domain_ids(db, actor)
    if not domains:
        return set()
    return set(
        db.scalars(
            select(SourceSystem.id).where(
                SourceSystem.application_domain_id.in_(domains)
            )
        )
    )


def can_manage_source_assets(
    db: Session, actor: Principal, source_id: int | None
) -> bool:
    # Source assignment is the sole bridge between technical Assets and application custody.
    allowed = writable_source_ids(db, actor)
    return allowed is None or (source_id is not None and source_id in allowed)


def can_manage_data_asset(db: Session, actor: Principal, asset: Asset) -> bool:
    # Check persisted source identity rather than owner metadata or browser-provided domain IDs.
    return can_manage_source_assets(db, actor, asset.source_system_id)


def require_asset_management(db: Session, actor: Principal, asset: Asset) -> None:
    # Every reusable write operation must enforce the same server-side custody boundary.
    if not can_manage_data_asset(db, actor, asset):
        raise HTTPException(403, "You cannot manage assets for this source system")


def require_source_asset_management(
    db: Session, actor: Principal, source_id: int | None
) -> None:
    # Creation and reassignment must be authorized for the proposed destination as well.
    if not can_manage_source_assets(db, actor, source_id):
        raise HTTPException(403, "You cannot manage assets for this source system")
