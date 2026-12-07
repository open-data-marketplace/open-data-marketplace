"""Authorized document-field browsing reuses ordinary Asset identities and visibility."""

from fastapi import HTTPException
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.assets.model import Asset, AssetRelationship, AssetRelationshipType, AssetType
from app.assets.relationship_service import read_asset
from app.assets.schemas import AssetPageResponse, AssetRead
from app.assets.semantics import DATASET_TYPES


def fields(asset_id: int, db: Session, offset: int, limit: int) -> AssetPageResponse:
    # Direct contains edges establish dataset membership; field_parent edges serve nested navigation independently.
    root = read_asset(asset_id, db)
    if not root.scan_eligible:
        raise HTTPException(404, "Asset not found")
    if root.asset_type.code not in DATASET_TYPES:
        raise HTTPException(422, "Choose a dataset to browse document fields")
    ids = (
        select(AssetRelationship.target_asset_id)
        .join(AssetRelationshipType)
        .where(
            AssetRelationship.source_asset_id == asset_id,
            AssetRelationshipType.code == "contains",
        )
    )
    query = (
        select(Asset)
        .join(AssetType)
        .where(
            Asset.id.in_(ids), AssetType.code == "field", Asset.scan_eligible.is_(True)
        )
    )
    total = db.scalar(select(func.count()).select_from(query.subquery())) or 0
    rows = db.scalars(query.order_by(Asset.name, Asset.id).offset(offset).limit(limit))
    return AssetPageResponse(
        items=[AssetRead.model_validate(item) for item in rows], total=total
    )
