"""Database and Schema filters follow explicit Asset containment, never parsed names."""

from fastapi import HTTPException
from sqlalchemy import select
from sqlalchemy.orm import Session, aliased
from sqlalchemy.sql.selectable import CTE

from app.assets.model import Asset, AssetRelationship, AssetRelationshipType, AssetType
from app.logical_data_models.link_schemas import LogicalLinkOption
from app.source_systems.model import SourceSystem


def containment_scope(identity: int, *, ancestors: bool = False) -> CTE:
    # DISTINCT terminates cycles and shared paths, following the existing Source-system browser pattern.
    paths = (
        select(Asset.id.label("asset_id"))
        .where(Asset.id == identity)
        .cte("logical_link_scope", recursive=True)
    )
    parent, child = aliased(Asset), aliased(Asset)
    edge_start = (
        AssetRelationship.target_asset_id
        if ancestors
        else AssetRelationship.source_asset_id
    )
    edge_end = (
        AssetRelationship.source_asset_id
        if ancestors
        else AssetRelationship.target_asset_id
    )
    return paths.union(
        select(edge_end.label("asset_id"))
        .select_from(paths)
        .join(AssetRelationship, edge_start == paths.c.asset_id)
        .join(
            AssetRelationshipType,
            AssetRelationshipType.id == AssetRelationship.relationship_type_id,
        )
        .join(parent, parent.id == AssetRelationship.source_asset_id)
        .join(child, child.id == AssetRelationship.target_asset_id)
        .where(
            AssetRelationshipType.code == "contains",
            parent.source_system_id.is_not_distinct_from(child.source_system_id),
        )
    )


def validate_scope(
    db: Session, database_id: int | None, schema_id: int | None
) -> int | None:
    # Both filters are optional, but supplied identities must be real containers with consistent ancestry.
    for identity, kind in ((database_id, "database"), (schema_id, "schema")):
        if (
            identity is not None
            and db.scalar(
                select(Asset.id)
                .join(AssetType)
                .where(Asset.id == identity, AssetType.code == kind)
            )
            is None
        ):
            raise HTTPException(
                422, f"Choose an available {kind.title()} Asset for the scope."
            )
    if database_id is not None and schema_id is not None:
        paths = containment_scope(database_id)
        if (
            db.scalar(select(paths.c.asset_id).where(paths.c.asset_id == schema_id))
            is None
        ):
            raise HTTPException(
                422, "The selected Schema is not contained in the selected Database."
            )
    return schema_id if schema_id is not None else database_id


def container_options(kind: str):
    # Container names retain Source-system and qualified identity so duplicate names remain distinguishable.
    return (
        select(
            Asset.id,
            Asset.name,
            Asset.display_name,
            AssetType.code,
            SourceSystem.name,
            Asset.external_qualified_name,
        )
        .join(AssetType, AssetType.id == Asset.asset_type_id)
        .outerjoin(SourceSystem, SourceSystem.id == Asset.source_system_id)
        .where(AssetType.code == kind)
    )


def current_scope(
    db: Session, asset_id: int
) -> tuple[LogicalLinkOption | None, LogicalLinkOption | None]:
    # Restore only recorded ancestor containers for the saved physical link; the scope is not persisted separately.
    paths = containment_scope(asset_id, ancestors=True)
    result: dict[str, LogicalLinkOption] = {}
    for kind in ("database", "schema"):
        row = db.execute(
            container_options(kind)
            .where(Asset.id.in_(select(paths.c.asset_id)))
            .order_by(Asset.id)
            .limit(1)
        ).first()
        if row is not None:
            result[kind] = LogicalLinkOption.model_validate(
                dict(
                    id=row[0],
                    name=row[2] or row[1],
                    kind=row[3],
                    context=row[4],
                    qualified_name=row[5],
                )
            )
    # Ambiguous, independently selected parents must not create a scope that cannot be submitted.
    database, schema = result.get("database"), result.get("schema")
    if database and schema:
        descendants = containment_scope(database.id)
        if (
            db.scalar(
                select(descendants.c.asset_id).where(
                    descendants.c.asset_id == schema.id
                )
            )
            is None
        ):
            database = None
    return database, schema
