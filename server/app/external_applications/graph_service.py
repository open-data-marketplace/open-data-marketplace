"""Read exact-domain relationship meaning and persisted technical lineage."""

from fastapi import HTTPException
from sqlalchemy import func, or_, select
from sqlalchemy.orm import Session

from app.assets import lineage_service, relationship_service
from app.assets.model import Asset
from app.assets.schemas import AssetSummary
from app.authorization.principal import ApplicationPrincipal
from app.external_applications import asset_service, catalog_service
from app.external_applications.asset_schemas import ApplicationAssetFilters
from app.external_applications.graph_schemas import (
    ApplicationAssetRelationship,
    ApplicationAssetRelationshipFilters,
    ApplicationAssetRelationshipPage,
    ApplicationLineageEdge,
    ApplicationLineageFilters,
    ApplicationLineageGraph,
    ApplicationLineageNode,
    ApplicationRelatedAsset,
    ApplicationRelationshipFilters,
    ApplicationRelationshipType,
    ApplicationRelationshipTypeFilters,
    ApplicationRelationshipTypePage,
    ApplicationTermRelationship,
    ApplicationTermRelationshipPage,
)
from app.external_applications.graph_scope import scoped_application_assets
from app.external_applications.service import current_application
from app.relationships.models.relationship import BusinessTermRelationship
from app.relationships.models.relationship_type import RelationshipType
from app.relationships.repository import (
    Object,
    ObjectGlossary,
    Subject,
    SubjectGlossary,
    published_visible,
)


def require_graph_reader(
    db: Session, actor: ApplicationPrincipal, permission: str, supporting: str
) -> ApplicationPrincipal:
    # Each graph capability requires its own live grant as well as ordinary endpoint read authority.
    if not isinstance(actor, ApplicationPrincipal):
        raise HTTPException(403, "Use an external application bearer token")
    return current_application(
        db,
        actor.application_id,
        actor.credential_id,
        actor.domain_id,
        {permission, supporting},
    )


def require_asset(db: Session, asset_id: int, actor: ApplicationPrincipal) -> None:
    # Explicit SQL validation cannot be bypassed by an Asset cached before this application's scope was applied.
    statement = asset_service.asset_query(
        actor.domain_id, ApplicationAssetFilters()
    ).with_only_columns(Asset.id)
    if db.scalar(statement.where(Asset.id == asset_id)) is None:
        raise HTTPException(404, "Asset not found in the application's Data Domain")


def related_asset(asset: AssetSummary) -> ApplicationRelatedAsset:
    # The shared relationship reader supplies a complete type, but no provider attributes enter this projection.
    assert asset.asset_type is not None
    return ApplicationRelatedAsset(
        id=asset.id,
        name=asset.name,
        display_name=asset.display_name,
        asset_type=asset.asset_type.code,
        qualified_name=asset.external_qualified_name,
    )


def list_asset_relationships(
    asset_id: int,
    filters: ApplicationAssetRelationshipFilters,
    db: Session,
    actor: ApplicationPrincipal,
) -> ApplicationAssetRelationshipPage:
    # Counts, paging and both endpoint identities are scoped before the shared inventory reader runs.
    actor = require_graph_reader(db, actor, "asset_relationship_read", "asset_read")
    require_asset(db, asset_id, actor)
    with scoped_application_assets(db, actor.domain_id):
        page = relationship_service.list_asset_relationships(
            asset_id,
            db,
            direction=filters.direction,
            relationship_type_ids=filters.relationship_type_ids,
            relationship_type_code=filters.relationship_type_code,
            target_asset_type_codes=filters.target_asset_type_codes,
            offset=filters.offset,
            limit=filters.limit,
        )
        items = [
            ApplicationAssetRelationship(
                id=edge.id,
                relationship_type_id=edge.relationship_type_id,
                type_code=edge.relationship_type.code,
                type_name=edge.relationship_type.name,
                source=related_asset(edge.source_asset),
                target=related_asset(edge.target_asset),
            )
            for edge in page.items
        ]
    return ApplicationAssetRelationshipPage(
        domain_id=actor.domain_id,
        items=items,
        total=page.total,
        offset=filters.offset,
        limit=filters.limit,
    )


def list_term_relationships(
    term_id: int,
    filters: ApplicationRelationshipFilters,
    db: Session,
    actor: ApplicationPrincipal,
) -> ApplicationTermRelationshipPage:
    # Canonical published endpoint visibility is shared with the existing relationship graph policy.
    actor = require_graph_reader(
        db, actor, "glossary_relationship_read", "glossary_read"
    )
    catalog_service.read_term(term_id, db, actor)
    ends = []
    if filters.direction in ("incoming", "both"):
        ends.append(BusinessTermRelationship.object_term_id == term_id)
    if filters.direction in ("outgoing", "both"):
        ends.append(BusinessTermRelationship.subject_term_id == term_id)
    statement = (
        select(
            BusinessTermRelationship.id,
            Subject.id.label("subject_term_id"),
            Subject.name.label("subject_name"),
            Object.id.label("object_term_id"),
            Object.name.label("object_name"),
            BusinessTermRelationship.owning_glossary_id,
            RelationshipType.id.label("relationship_type_id"),
            RelationshipType.key.label("type_key"),
            RelationshipType.label.label("type_label"),
            RelationshipType.inverse_label.label("type_inverse_label"),
            BusinessTermRelationship.is_critical,
        )
        .select_from(BusinessTermRelationship)
        .join(Subject, Subject.id == BusinessTermRelationship.subject_term_id)
        .join(Object, Object.id == BusinessTermRelationship.object_term_id)
        .join(SubjectGlossary, SubjectGlossary.id == Subject.glossary_id)
        .join(ObjectGlossary, ObjectGlossary.id == Object.glossary_id)
        .join(
            RelationshipType,
            RelationshipType.id == BusinessTermRelationship.relationship_type_id,
        )
        .where(
            published_visible(actor),
            or_(*ends),
            Subject.kind == "business_term",
            Object.kind == "business_term",
            Subject.current.is_(True),
            Object.current.is_(True),
            Subject.status == "published",
            Object.status == "published",
            SubjectGlossary.is_collection.is_(False),
            ObjectGlossary.is_collection.is_(False),
            BusinessTermRelationship.owning_glossary_id == Subject.glossary_id,
            RelationshipType.glossary_id == Subject.glossary_id,
        )
    )
    if filters.relationship_type_ids:
        statement = statement.where(
            RelationshipType.id.in_(filters.relationship_type_ids)
        )
    total = db.scalar(select(func.count()).select_from(statement.subquery())) or 0
    rows = db.execute(
        statement.order_by(BusinessTermRelationship.id)
        .offset(filters.offset)
        .limit(filters.limit)
    ).mappings()
    return ApplicationTermRelationshipPage(
        domain_id=actor.domain_id,
        items=[ApplicationTermRelationship.model_validate(row) for row in rows],
        total=total,
        offset=filters.offset,
        limit=filters.limit,
    )


def list_relationship_types(
    glossary_id: int,
    filters: ApplicationRelationshipTypeFilters,
    db: Session,
    actor: ApplicationPrincipal,
) -> ApplicationRelationshipTypePage:
    # Vocabulary belongs to one readable Glossary and grants neither assertion maintenance nor publication.
    actor = require_graph_reader(
        db, actor, "glossary_relationship_read", "glossary_read"
    )
    catalog_service.read_glossary(glossary_id, db, actor)
    statement = select(RelationshipType).where(
        RelationshipType.glossary_id == glossary_id
    )
    if not filters.include_retired:
        statement = statement.where(RelationshipType.state == "active")
    if filters.search.strip():
        query = filters.search.strip()
        statement = statement.where(
            or_(
                RelationshipType.key.contains(query, autoescape=True),
                RelationshipType.label.contains(query, autoescape=True),
                RelationshipType.description.contains(query, autoescape=True),
            )
        )
    total = db.scalar(select(func.count()).select_from(statement.subquery())) or 0
    rows = db.scalars(
        statement.order_by(RelationshipType.id)
        .offset(filters.offset)
        .limit(filters.limit)
    )
    return ApplicationRelationshipTypePage(
        domain_id=actor.domain_id,
        items=[ApplicationRelationshipType.model_validate(row) for row in rows],
        total=total,
        offset=filters.offset,
        limit=filters.limit,
    )


def read_lineage(
    asset_id: int,
    filters: ApplicationLineageFilters,
    db: Session,
    actor: ApplicationPrincipal,
) -> ApplicationLineageGraph:
    # Domain restrictions apply inside traversal, before graph limits and containment-context expansion.
    actor = require_graph_reader(db, actor, "lineage_read", "asset_read")
    require_asset(db, asset_id, actor)
    with scoped_application_assets(db, actor.domain_id):
        graph = lineage_service.read_lineage(
            asset_id,
            db,
            direction=filters.direction,
            depth=filters.depth,
            level=filters.level,
            provider="persisted",
        )
    return ApplicationLineageGraph(
        root_asset_id=graph.root_asset_id,
        root_asset_type=graph.root_asset_type,
        root_asset=graph.root_asset,
        level=graph.level,
        direction=graph.direction,
        depth=graph.depth,
        truncated=graph.truncated,
        scope_domain_id=actor.domain_id,
        scope_limited=True,
        nodes=[
            ApplicationLineageNode(
                id=node.id,
                name=node.name,
                display_name=node.display_name,
                asset_type=node.asset_type,
                status=node.status,
                source_system_id=node.source_system.id if node.source_system else None,
                qualified_name=node.external_qualified_name,
                catalog=node.catalog,
                schema_context=node.schema_context,
                table=node.table,
                distance=node.distance,
                direction=node.direction,
            )
            for node in graph.nodes
        ],
        edges=[
            ApplicationLineageEdge(
                id=edge.id,
                source_asset_id=edge.source_asset_id,
                target_asset_id=edge.target_asset_id,
            )
            for edge in graph.edges
        ],
    )
