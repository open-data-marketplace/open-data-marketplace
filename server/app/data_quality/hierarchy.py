"""Derive effective quality from physical containment, never from lineage or snapshots."""

from datetime import UTC, datetime

from fastapi import HTTPException
from sqlalchemy import or_, select
from sqlalchemy.orm import Session, aliased

from app.assets.default_metamodel import CONTAINS_CODE
from app.assets.model import (
    Asset,
    AssetRelationship,
    AssetRelationshipType,
    AssetRelationshipTypeConstraint,
    AssetType,
)
from app.data_quality.model import DataQualityCheck
from app.data_quality.schemas import (
    DataQualityAssetAggregate,
    DataQualityAssetContribution,
    DataQualityScoreSummary,
)
from app.data_quality.scoring import calculate_asset_quality, load_quality_evidence
from app.data_quality.service import _read_asset

MAX_HIERARCHY_ASSETS = 10_000
MAX_HIERARCHY_LEVELS = 100


def containment_asset_ids(db: Session, asset_id: int) -> list[int]:
    """Walk complete, bounded levels; each reachable Asset contributes at most once."""
    visited = {asset_id}
    frontier = [asset_id]
    source, target = aliased(Asset), aliased(Asset)
    constraint = AssetRelationshipTypeConstraint
    configured_pairs = (
        select(constraint.id)
        .where(constraint.relationship_type_id == AssetRelationshipType.id)
        .exists()
    )
    matching_pair = (
        select(constraint.id)
        .where(
            constraint.relationship_type_id == AssetRelationshipType.id,
            constraint.source_asset_type_id == source.asset_type_id,
            constraint.target_asset_type_id == target.asset_type_id,
        )
        .exists()
    )
    for _ in range(MAX_HIERARCHY_LEVELS):
        children = list(
            db.scalars(
                select(target.id)
                .select_from(AssetRelationship)
                .join(
                    AssetRelationshipType,
                    AssetRelationshipType.id == AssetRelationship.relationship_type_id,
                )
                .join(source, source.id == AssetRelationship.source_asset_id)
                .join(target, target.id == AssetRelationship.target_asset_id)
                .where(
                    source.id.in_(frontier),
                    target.id.not_in(visited),
                    AssetRelationshipType.code == CONTAINS_CODE,
                    AssetRelationshipType.is_active.is_(True),
                    # Empty constraints mean unrestricted types in the existing metamodel.
                    or_(~configured_pairs, matching_pair),
                    or_(
                        source.id != target.id,
                        AssetRelationshipType.allow_self.is_(True),
                    ),
                )
                .distinct()
                .order_by(target.id)
                .limit(MAX_HIERARCHY_ASSETS + 1)
            )
        )
        if not children:
            return sorted(visited)
        visited.update(children)
        if len(visited) > MAX_HIERARCHY_ASSETS:
            raise HTTPException(
                422, "Physical containment exceeds the quality aggregation Asset limit"
            )
        frontier = children
    # Never present a truncated hierarchy as a complete quality assurance summary.
    raise HTTPException(
        422, "Physical containment exceeds the quality aggregation depth limit"
    )


def read_asset_aggregate(
    db: Session,
    asset_id: int,
    *,
    offset: int = 0,
    limit: int = 10,
    now: datetime | None = None,
) -> DataQualityAssetAggregate:
    """Apply the direct scoring policy once to distinct checks across valid containment."""
    _read_asset(asset_id, db)
    asset_ids = containment_asset_ids(db, asset_id)
    checks, results = load_quality_evidence(db, asset_ids)
    assessed_at = now or datetime.now(UTC).replace(tzinfo=None)
    checks_by_asset: dict[int, list[DataQualityCheck]] = {}
    for check in checks:
        checks_by_asset.setdefault(check.asset_id, []).append(check)
    effective = DataQualityScoreSummary.model_validate(
        calculate_asset_quality(checks, results, assessed_at)
    )
    direct = DataQualityScoreSummary.model_validate(
        calculate_asset_quality(checks_by_asset.get(asset_id, []), results, assessed_at)
    )
    descendant_contributors = len(set(checks_by_asset) - {asset_id})
    # Only the small evidence page needs names; no histories or ORM relationships are loaded.
    page_ids = sorted(checks_by_asset)[offset : offset + limit]
    contributors = (
        list(
            db.execute(
                select(
                    Asset.id,
                    Asset.name,
                    Asset.display_name,
                    AssetType.name.label("type_name"),
                )
                .join(AssetType, AssetType.id == Asset.asset_type_id)
                .where(Asset.id.in_(page_ids))
                .order_by(Asset.id)
            )
        )
        if page_ids
        else []
    )
    return DataQualityAssetAggregate(
        **effective.model_dump(),
        asset_id=asset_id,
        aggregation_type="aggregated" if descendant_contributors else "direct",
        direct=direct,
        descendant_assets=len(asset_ids) - 1,
        contributing_assets=len(checks_by_asset),
        contributing_descendant_assets=descendant_contributors,
        assets=[
            DataQualityAssetContribution(
                asset_id=row.id,
                name=row.display_name or row.name,
                asset_type_name=row.type_name,
                quality=DataQualityScoreSummary.model_validate(
                    calculate_asset_quality(
                        checks_by_asset[row.id], results, assessed_at
                    )
                ),
            )
            for row in contributors
        ],
        offset=offset,
        limit=limit,
    )
