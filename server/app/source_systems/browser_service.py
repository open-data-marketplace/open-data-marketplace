"""Paginated catalogue browsing without connector-specific identity parsing."""

from collections import defaultdict

from fastapi import HTTPException
from sqlalchemy import case, func, or_, select
from sqlalchemy.orm import Session, aliased
from sqlalchemy.sql.selectable import CTE

from app.assets.attribute_values import read_value
from app.assets.model import (
    Asset,
    AssetAttributeType,
    AssetAttributeValue,
    AssetRelationship,
    AssetRelationshipType,
    AssetStatus,
    AssetType,
)
from app.assets.service import _require_role, is_managed_manual_asset
from app.source_systems.browser_schemas import (
    SourceAssetPage,
    SourceAssetRead,
    SourceContainerRead,
    SourceRelationshipPage,
    SourceRelationshipRead,
    TechnicalAssetCode,
)
from app.source_systems.schemas import TechnicalAssetCounts
from app.source_systems.service import (
    MANAGE_MESSAGE,
    SOURCE_SYSTEM_MANAGER_ROLES,
    get_source_system,
)
from app.users.model import User


def list_source_containers(system_id: int, db: Session) -> list[SourceContainerRead]:
    # Catalogue readers browse saved containers without contacting the source.
    source_system = get_source_system(system_id, db)
    # Catalog-root adapters browse schemas; the workflow is described by capabilities, not a connector name.
    from app.connectors.registry import create_default_registry

    profile = create_default_registry().configuration(source_system.source_type)
    container_type = (
        "schema"
        if profile and profile.container_kinds[:1] == ["catalog"]
        else "database"
    )
    return [
        SourceContainerRead(id=asset_id, name=name, asset_type_code=code)
        for asset_id, name, code in db.execute(
            select(Asset.id, Asset.name, AssetType.code)
            .join(AssetType)
            .where(
                Asset.source_system_id == system_id,
                AssetType.code == container_type,
            )
            .order_by(Asset.name, Asset.id)
        )
    ]


def source_asset_containment(
    system_id: int, roots: list[int], *, reverse: bool = False
) -> CTE:
    # Start from the requested page/container so unrelated source ancestry is never materialized first.
    parent, child = aliased(Asset), aliased(Asset)
    edges = (
        select(
            AssetRelationship.source_asset_id.label("ancestor_id"),
            AssetRelationship.target_asset_id.label("descendant_id"),
        )
        .join(AssetRelationshipType)
        .join(parent, parent.id == AssetRelationship.source_asset_id)
        .join(child, child.id == AssetRelationship.target_asset_id)
        .where(
            AssetRelationshipType.code == "contains",
            parent.source_system_id == system_id,
            child.source_system_id == system_id,
        )
        .subquery("containment_edges")
    )
    anchor = edges.c.descendant_id if reverse else edges.c.ancestor_id
    paths = (
        select(edges.c.ancestor_id, edges.c.descendant_id)
        .where(anchor.in_(roots))
        .cte("containment_paths", recursive=True)
    )
    # Both directions retain original parent/child orientation; UNION terminates cycles and deduplicates diamonds.
    step = (
        select(edges.c.ancestor_id, paths.c.descendant_id)
        .select_from(paths)
        .join(edges, edges.c.descendant_id == paths.c.ancestor_id)
        if reverse
        else select(paths.c.ancestor_id, edges.c.descendant_id)
        .select_from(paths)
        .join(edges, paths.c.descendant_id == edges.c.ancestor_id)
    )
    return paths.union(step)


def list_source_assets(
    system_id: int,
    db: Session,
    *,
    asset_type_codes: list[TechnicalAssetCode] | None = None,
    container_id: int | None = None,
    search: str = "",
    status: AssetStatus | None = None,
    offset: int = 0,
    limit: int = 25,
) -> SourceAssetPage:
    # Both catalogue routes use the same source membership and containment rules.
    source = get_source_system(system_id, db)
    conditions = [Asset.source_system_id == system_id]
    if asset_type_codes:
        conditions.append(AssetType.code.in_(asset_type_codes))
    if container_id is not None:
        if (
            db.scalar(
                select(Asset.id).where(
                    Asset.id == container_id, Asset.source_system_id == system_id
                )
            )
            is None
        ):
            raise HTTPException(status_code=404, detail="Container asset not found")
        paths = source_asset_containment(system_id, [container_id])
        conditions.append(
            Asset.id.in_(
                select(paths.c.descendant_id).where(
                    paths.c.ancestor_id == container_id,
                    paths.c.descendant_id != container_id,
                )
            )
        )
    if search.strip():
        conditions.append(
            or_(
                Asset.name.contains(search.strip(), autoescape=True),
                Asset.description.contains(search.strip(), autoescape=True),
            )
        )
    if status:
        conditions.append(Asset.status == status)
    query = select(Asset, AssetType.code).join(AssetType).where(*conditions)
    total = db.scalar(select(func.count()).select_from(query.subquery())) or 0
    # Named Assets precede incidental description matches so catalog searches remain discoverable.
    if search.strip():
        query = query.order_by(
            case((Asset.name.contains(search.strip(), autoescape=True), 0), else_=1)
        )
    rows = db.execute(
        query.order_by(Asset.name, Asset.id).offset(offset).limit(limit)
    ).all()
    items = {
        asset.id: SourceAssetRead(
            id=asset.id,
            name=asset.display_name or asset.name,
            description=asset.description,
            asset_type_code=code,
            status=asset.status,
            last_seen_at=asset.last_seen_at,
            metadata_json=asset.metadata_json,
        )
        for asset, code in rows
    }
    if not items:
        return SourceAssetPage(items=[], total=total)
    # Only page roots contribute descendant counts, including retained manual/cyclic containment.
    paths = source_asset_containment(system_id, list(items))
    counts: dict[int, dict[str, int]] = defaultdict(dict)
    for ancestor_id, code, count in db.execute(
        select(paths.c.ancestor_id, AssetType.code, func.count(Asset.id))
        .join(Asset, Asset.id == paths.c.descendant_id)
        .join(AssetType)
        .where(
            paths.c.ancestor_id.in_(items),
            paths.c.ancestor_id != paths.c.descendant_id,
        )
        .group_by(paths.c.ancestor_id, AssetType.code)
    ):
        # Schema is the public alias of the internal schema_count field.
        if code == "schema" or code in TechnicalAssetCounts.model_fields:
            counts[ancestor_id][code] = count
    for item in items.values():
        item.descendant_counts = TechnicalAssetCounts.model_validate(counts[item.id])
    # Walk upward from the page for hierarchy; never infer parents from names or scan unrelated roots.
    paths = source_asset_containment(system_id, list(items), reverse=True)
    for child_id, ancestor, code in db.execute(
        select(paths.c.descendant_id, Asset, AssetType.code)
        .join(Asset, Asset.id == paths.c.ancestor_id)
        .join(AssetType)
        .where(
            paths.c.descendant_id.in_(items),
            paths.c.ancestor_id != paths.c.descendant_id,
            AssetType.code.in_(["database", "schema", "table", "view", "collection"]),
        )
        .order_by(Asset.id)
    ):
        item = items[child_id]
        if code == "database" and item.database_id is None:
            item.database_id, item.database_name = ancestor.id, ancestor.name
        elif code == "schema" and item.schema_id is None:
            item.schema_id, item.schema_name = ancestor.id, ancestor.name
        elif code in {"table", "view", "collection"} and item.table_id is None:
            item.table_id, item.table_name = ancestor.id, ancestor.name
    attribute_rows: dict[tuple[int, int], list[AssetAttributeValue]] = defaultdict(list)
    definitions: dict[int, AssetAttributeType] = {}
    for value, definition in db.execute(
        select(AssetAttributeValue, AssetAttributeType)
        .join(AssetAttributeValue.attribute_type)
        .where(
            AssetAttributeValue.asset_id.in_(items),
            AssetAttributeType.is_active.is_(True),
            AssetAttributeType.code.in_(
                [
                    "row_count",
                    "table_type",
                    "view_type",
                    "native_type",
                    "data_type",
                    "nullable",
                ]
            ),
        )
        .order_by(AssetAttributeValue.position)
    ):
        definitions[definition.id] = definition
        attribute_rows[value.asset_id, definition.id].append(value)
    for (asset_id, definition_id), values in attribute_rows.items():
        definition = definitions[definition_id]
        items[asset_id].attributes[definition.code] = read_value(
            definition.data_type, definition.is_multi_value, values
        )
    for asset, code in rows:
        metadata = asset.metadata_json or {}
        if code == "column" and is_managed_manual_asset(asset, source):
            # The browser reads the same current Column fields as the maintenance API.
            for key in ("data_type", "nullable", "ordinal_position"):
                items[asset.id].attributes[key] = metadata.get(key)
        owner = metadata.get("_source_sync")
        properties = owner.get("properties") if isinstance(owner, dict) else None
        if isinstance(properties, dict):
            estimated = properties.get("row_count_is_estimated")
            if isinstance(estimated, bool):
                items[asset.id].row_count_estimated = estimated
    return SourceAssetPage(items=list(items.values()), total=total)


def list_source_relationships(
    system_id: int,
    db: Session,
    user: User,
    *,
    search: str = "",
    offset: int = 0,
    limit: int = 25,
) -> SourceRelationshipPage:
    _require_role(user, SOURCE_SYSTEM_MANAGER_ROLES, MANAGE_MESSAGE)
    get_source_system(system_id, db)
    source, target = aliased(Asset), aliased(Asset)
    query = (
        select(
            AssetRelationship.id,
            source.id.label("source_asset_id"),
            source.name.label("source_name"),
            AssetRelationshipType.code.label("relationship_type_code"),
            AssetRelationshipType.name.label("relationship_type_name"),
            target.id.label("target_asset_id"),
            target.name.label("target_name"),
        )
        .join(AssetRelationshipType)
        .join(source, source.id == AssetRelationship.source_asset_id)
        .join(target, target.id == AssetRelationship.target_asset_id)
        .where(
            or_(
                source.source_system_id == system_id,
                target.source_system_id == system_id,
            )
        )
    )
    if search.strip():
        query = query.where(
            or_(
                source.name.contains(search.strip(), autoescape=True),
                target.name.contains(search.strip(), autoescape=True),
                AssetRelationshipType.name.contains(search.strip(), autoescape=True),
            )
        )
    total = db.scalar(select(func.count()).select_from(query.subquery())) or 0
    rows = db.execute(
        query.order_by(source.name, target.name, AssetRelationship.id)
        .offset(offset)
        .limit(limit)
    ).mappings()
    return SourceRelationshipPage(
        items=[SourceRelationshipRead.model_validate(row) for row in rows], total=total
    )
