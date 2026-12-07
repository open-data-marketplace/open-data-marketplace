"""Resolve curated Data ownership without copying assignments to descendants."""

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.assets.model import Asset, AssetRelationship, AssetRelationshipType
from app.assets.schemas import AssetOwnerAssignment, AssetOwnership, AssetOwnerUser
from app.users.model import User


def resolve_ownership(asset: Asset, db: Session) -> AssetOwnership:
    """Nearest contains ancestor wins; conflicting nearest owners need a choice."""
    frontier = [asset]
    visited = {asset.id}
    while frontier:
        assignments = []
        for candidate in frontier:
            if candidate.data_owner_id is None:
                continue
            owner = db.get(User, candidate.data_owner_id)
            if owner is None or candidate.data_owner_since is None:
                raise RuntimeError("Invalid persisted Asset data owner assignment")
            assignments.append(
                AssetOwnerAssignment(
                    owner=AssetOwnerUser.model_validate(owner),
                    owner_since=candidate.data_owner_since,
                    asset_id=candidate.id,
                    asset_name=candidate.display_name or candidate.name,
                )
            )
        if assignments:
            assignments.sort(key=lambda assignment: assignment.asset_id or 0)
            if len({assignment.owner.id for assignment in assignments}) > 1:
                return AssetOwnership(conflicts=assignments)
            # A shared owner reached by several paths has a stable source.
            return AssetOwnership(effective=assignments[0])

        # Walk complete levels, not paged relationship previews. Visited IDs
        # terminate cycles and deduplicate ancestors reached along several paths.
        parents = db.scalars(
            select(Asset)
            .join(AssetRelationship, AssetRelationship.source_asset_id == Asset.id)
            .join(AssetRelationshipType)
            .where(
                AssetRelationship.target_asset_id.in_([node.id for node in frontier]),
                AssetRelationshipType.code == "contains",
                Asset.id.not_in(visited),
            )
            .distinct()
        ).all()
        frontier = list(parents)
        visited.update(parent.id for parent in frontier)
    return AssetOwnership()
