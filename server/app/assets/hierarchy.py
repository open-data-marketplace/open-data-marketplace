"""Read physical ancestry from containment and Source System identities."""

import logging

from sqlalchemy import or_, select
from sqlalchemy.orm import Session, aliased

from app.assets.default_metamodel import CONTAINS_CODE, DEFAULT_ASSET_TYPES
from app.assets.model import (
    Asset,
    AssetRelationship,
    AssetRelationshipType,
    AssetRelationshipTypeConstraint,
    AssetType,
)
from app.assets.schemas import AssetHierarchyNode
from app.source_systems.model import SourceSystem

logger = logging.getLogger(__name__)
PHYSICAL_TYPES = {kind.code for kind in DEFAULT_ASSET_TYPES}


def read_hierarchy(
    asset: Asset, db: Session, *, include_source_context: bool = True
) -> list[AssetHierarchyNode]:
    """Load the readable containment graph in one query, then follow unambiguous parents."""
    if asset.asset_type.code not in PHYSICAL_TYPES:
        return []

    # UNION visits each identity once, terminating cycles without a depth-dependent query loop.
    ancestors = select(Asset.id).where(Asset.id == asset.id).cte(recursive=True)
    parent, child = aliased(Asset), aliased(Asset)
    constraint = AssetRelationshipTypeConstraint
    configured = (
        select(constraint.id)
        .where(constraint.relationship_type_id == AssetRelationshipType.id)
        .exists()
    )
    matching = (
        select(constraint.id)
        .where(
            constraint.relationship_type_id == AssetRelationshipType.id,
            constraint.source_asset_type_id == parent.asset_type_id,
            constraint.target_asset_type_id == child.asset_type_id,
        )
        .exists()
    )
    edges = (
        select(
            parent.id,
            parent.name,
            parent.display_name,
            AssetType.code,
            AssetType.name.label("type_name"),
            AssetRelationship.target_asset_id.label("child_id"),
        )
        .select_from(AssetRelationship)
        .join(parent, parent.id == AssetRelationship.source_asset_id)
        .join(child, child.id == AssetRelationship.target_asset_id)
        .join(AssetType, AssetType.id == parent.asset_type_id)
        .join(AssetRelationshipType)
        .where(
            AssetRelationshipType.code == CONTAINS_CODE,
            AssetRelationshipType.is_active.is_(True),
            AssetType.code.in_(PHYSICAL_TYPES),
            or_(~configured, matching),
        )
    )
    ancestors = ancestors.union(
        edges.with_only_columns(parent.id).join(
            ancestors, ancestors.c.id == AssetRelationship.target_asset_id
        )
    )
    # ORM visibility criteria also apply to the aliases inside the recursive query.
    rows = db.execute(
        edges.where(AssetRelationship.target_asset_id.in_(select(ancestors.c.id)))
    ).all()
    parents: dict[int, dict[int, AssetHierarchyNode]] = {}
    for row in rows:
        parents.setdefault(row.child_id, {})[row.id] = AssetHierarchyNode(
            id=row.id,
            type=row.code,
            label=row.type_name,
            name=row.display_name or row.name or row.type_name,
        )

    nodes = [
        AssetHierarchyNode(
            id=asset.id,
            type=asset.asset_type.code,
            label=asset.asset_type.name,
            name=asset.display_name or asset.name or asset.asset_type.name,
            is_current=True,
        )
    ]
    visited = {asset.id}
    while candidates := parents.get(nodes[-1].id):
        # Multiple parents are valid graph data, but must not be misrepresented as one linear path.
        if len(candidates) != 1 or next(iter(candidates)) in visited:
            logger.warning(
                "Incomplete physical hierarchy for Asset %s: ambiguous or cyclic parents",
                asset.id,
            )
            break
        node = next(iter(candidates.values()))
        nodes.append(node)
        visited.add(node.id)
    nodes.reverse()

    # A Source System is a separate resource, not an invented System Asset or a parsed URI segment.
    source = (
        db.scalar(select(SourceSystem).where(SourceSystem.id == asset.source_system_id))
        if include_source_context and asset.source_system_id is not None
        else None
    )
    if source is not None:
        nodes.insert(
            0,
            AssetHierarchyNode(
                id=source.id,
                type="source_system",
                label="Source system",
                name=source.name,
            ),
        )
    return nodes
