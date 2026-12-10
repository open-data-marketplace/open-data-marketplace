"""Non-committing confidentiality queries and the five supported inheritance edges."""

from sqlalchemy import Select, and_, case, delete, func, literal, or_, select, union_all
from sqlalchemy.orm import Session, aliased, joinedload

from app.assets.model import Asset, AssetRelationship, AssetRelationshipType, AssetType
from app.business_terms.models.term import BusinessTerm
from app.classifications.definitions import ClassificationTargetType as Kind
from app.classifications.model import ClassificationAssignment as Assignment
from app.classifications.schemas import ClassificationTargetSummary
from app.classifications.schemas import TargetReference as Target
from app.critical_data_elements.model import CriticalDataElement as CDE
from app.critical_data_elements.repository import related_asset_pairs
from app.data_products.model import (
    DataProduct,
    DataProductAsset,
    DataProductBusinessTerm,
)
from app.domains.model import Domain
from app.tags.entity_types import TagEntityType
from app.tags.models import Tag, TagAssignment
from app.tags.targets import visible_targets
from app.users.model import User

MODELS = {
    Kind.DATA_ASSET: Asset,
    Kind.CRITICAL_DATA_ELEMENT: CDE,
    Kind.DATA_PRODUCT: DataProduct,
    Kind.TAG: Tag,
}
TAG_TYPES = {
    Kind.DATA_ASSET: TagEntityType.DATA_ASSET,
    Kind.CRITICAL_DATA_ELEMENT: TagEntityType.CRITICAL_DATA_ELEMENT,
    Kind.DATA_PRODUCT: TagEntityType.DATA_PRODUCT,
}
MAX_NODES = 10000
MAX_EDGES = 30000


def target_query(kind: Kind, actor: User | None = None) -> Select:
    # CDE reads reuse private glossary scope; the other target types share authenticated catalogue reads.
    if actor is not None and kind in TAG_TYPES:
        return visible_targets(TAG_TYPES[kind], actor)
    return select(MODELS[kind].id)


def matching_ids(
    db: Session, targets: set[Target], actor: User | None = None
) -> set[Target]:
    # At most four queries validate whole batches and redact sources, never one query per target.
    found: set[Target] = set()
    for kind in Kind:
        identities = [row.target_id for row in targets if row.target_type == kind]
        if identities:
            found.update(
                Target(target_type=kind, target_id=identity)
                for identity in db.scalars(
                    target_query(kind, actor).where(MODELS[kind].id.in_(identities))
                )
            )
    return found


def assignment_predicate(targets: set[Target]):
    # Include both identity components because every entity table can reuse the same numeric ID.
    return or_(
        *(
            and_(
                Assignment.target_type == kind.value,
                Assignment.target_id.in_(
                    [row.target_id for row in targets if row.target_type == kind]
                ),
            )
            for kind in Kind
            if any(row.target_type == kind for row in targets)
        )
    )


def direct_assignments(db: Session, targets: set[Target]) -> dict[Target, Assignment]:
    # One eager query loads all relevant direct levels without lazy relationship requests.
    if not targets:
        return {}
    rows = db.scalars(
        select(Assignment)
        .where(assignment_predicate(targets))
        .execution_options(populate_existing=True)
        .options(joinedload(Assignment.classification))
    )
    return {
        Target(target_type=Kind(row.target_type), target_id=row.target_id): row
        for row in rows
    }


def list_assignments(
    db: Session,
    actor: User,
    target_type: Kind | None,
    target_id: int | None,
    classification_id: int | None,
    offset: int,
    limit: int,
) -> tuple[list[Assignment], int]:
    # Missing or inaccessible polymorphic targets disappear before counts and paging.
    statement = select(Assignment).where(
        or_(
            *(
                and_(
                    Assignment.target_type == kind.value,
                    Assignment.target_id.in_(target_query(kind, actor)),
                )
                for kind in Kind
            )
        )
    )
    for column, value in (
        (Assignment.target_type, target_type),
        (Assignment.target_id, target_id),
        (Assignment.classification_id, classification_id),
    ):
        if value is not None:
            statement = statement.where(column == value)
    total = db.scalar(select(func.count()).select_from(statement.subquery())) or 0
    rows = db.scalars(
        statement.options(joinedload(Assignment.classification))
        .order_by(Assignment.id)
        .offset(offset)
        .limit(limit)
    )
    return list(rows), total


def containment_edges(identities: list[int] | Select, *, reverse: bool) -> Select:
    # Namespaces and views carry containment paths but never originate or receive inherited labels.
    # Strictly increasing hierarchy positions exclude cycles and malformed upward edges.
    parent, child = aliased(Asset), aliased(Asset)
    parent_type, child_type = aliased(AssetType), aliased(AssetType)
    positions = {
        "database": 0,
        "catalog": 1,
        "schema": 2,
        "table": 3,
        "view": 3,
        "column": 4,
        "collection": 3,
        "field": 4,
    }
    walk = (
        select(Asset.id.label("root_id"), Asset.id.label("node_id"))
        .join(AssetType)
        .where(
            Asset.id.in_(identities),
            AssetType.code.in_(
                ("table", "collection", "column", "field")
                if reverse
                else ("database", "table", "collection", "field")
            ),
        )
        .cte(recursive=True)
    )
    next_id = parent.id if reverse else child.id
    step = (
        select(walk.c.root_id, next_id)
        .select_from(walk)
        .join(
            AssetRelationship,
            (
                AssetRelationship.target_asset_id
                if reverse
                else AssetRelationship.source_asset_id
            )
            == walk.c.node_id,
        )
        .join(
            AssetRelationshipType,
            AssetRelationshipType.id == AssetRelationship.relationship_type_id,
        )
        .join(parent, parent.id == AssetRelationship.source_asset_id)
        .join(child, child.id == AssetRelationship.target_asset_id)
        .join(parent_type, parent_type.id == parent.asset_type_id)
        .join(child_type, child_type.id == child.asset_type_id)
        .where(
            AssetRelationshipType.code.in_(("contains", "field_parent")),
            parent_type.code.in_(positions),
            child_type.code.in_(positions),
            # Nested fields share a semantic level; UNION DISTINCT bounds even a malformed manual cycle.
            (
                (
                    case(positions, value=parent_type.code)
                    < case(positions, value=child_type.code)
                )
                | (
                    (AssetRelationshipType.code == "field_parent")
                    & (parent_type.code == "field")
                    & (child_type.code == "field")
                )
            ),
        )
    )
    walk = walk.union(step)
    node, node_type = aliased(Asset), aliased(AssetType)
    return (
        select(
            (walk.c.node_id if reverse else walk.c.root_id).label("source_id"),
            (walk.c.root_id if reverse else walk.c.node_id).label("target_id"),
        )
        .join(node, node.id == walk.c.node_id)
        .join(node_type, node_type.id == node.asset_type_id)
        .where(
            walk.c.node_id != walk.c.root_id,
            node_type.code.in_(
                ("database", "table", "collection", "field")
                if reverse
                else ("table", "collection", "column", "field")
            ),
        )
    )


def inheritance_edge_query(frontier: set[Target] | None, *, reverse: bool) -> Select:
    # Individual resolution and SQL discovery share these exact five supported relationship rules.
    # A missing frontier requests a database-side edge relation; no graph rows enter Python.
    all_targets = frontier is None
    frontier = frontier or set()
    statements: list[Select] = []
    assets: list[int] | Select = (
        select(Asset.id)
        if all_targets
        else [row.target_id for row in frontier if row.target_type == Kind.DATA_ASSET]
    )
    if all_targets or (isinstance(assets, list) and len(assets) > 0):
        pairs = containment_edges(assets, reverse=reverse).subquery()
        statements.append(
            select(
                literal(Kind.DATA_ASSET.value),
                pairs.c.source_id,
                literal(Kind.DATA_ASSET.value),
                pairs.c.target_id,
            )
        )
    products = (
        select(DataProduct.id.label("source_id"), Asset.id.label("target_id"))
        .join(DataProductAsset, DataProductAsset.data_product_id == DataProduct.id)
        .join(Asset, Asset.id == DataProductAsset.asset_id)
    )
    # Restrict the published semantic mapping before DISTINCT can materialize unrelated pairs.
    mapped_statement = related_asset_pairs()
    if all_targets:
        pass
    elif reverse:
        mapped_statement = mapped_statement.where(Asset.id.in_(assets))
    else:
        cde_ids = [
            row.target_id
            for row in frontier
            if row.target_type == Kind.CRITICAL_DATA_ELEMENT
        ]
        mapped_statement = mapped_statement.where(
            DataProductBusinessTerm.business_term_id.in_(
                select(CDE.business_term_id).where(CDE.id.in_(cde_ids))
            )
        )
    mapped = mapped_statement.subquery()
    cdes = select(CDE.id.label("source_id"), mapped.c.asset_id.label("target_id")).join(
        mapped, mapped.c.term_id == CDE.business_term_id
    )
    for kind, statement in (
        (Kind.DATA_PRODUCT, products),
        (Kind.CRITICAL_DATA_ELEMENT, cdes),
    ):
        identities = (
            assets
            if reverse
            else select(MODELS[kind].id)
            if all_targets
            else [row.target_id for row in frontier if row.target_type == kind]
        )
        if all_targets or (isinstance(identities, list) and len(identities) > 0):
            pairs = statement.subquery()
            statements.append(
                select(
                    literal(kind.value),
                    pairs.c.source_id,
                    literal(Kind.DATA_ASSET.value),
                    pairs.c.target_id,
                ).where(
                    (pairs.c.target_id if reverse else pairs.c.source_id).in_(
                        identities
                    )
                )
            )
    for kind, tag_type in TAG_TYPES.items():
        model = MODELS[kind]
        identities = (
            select(model.id if reverse else Tag.id)
            if all_targets
            else [
                row.target_id
                for row in frontier
                if row.target_type == (kind if reverse else Kind.TAG)
            ]
        )
        if all_targets or (isinstance(identities, list) and len(identities) > 0):
            statement = (
                select(literal(Kind.TAG.value), Tag.id, literal(kind.value), model.id)
                .select_from(Tag)
                .join(TagAssignment, TagAssignment.tag_id == Tag.id)
                .join(model, model.id == TagAssignment.entity_id)
                .where(
                    TagAssignment.entity_type == tag_type.value,
                    TagAssignment.source_system_id.is_(None),
                    (model.id if reverse else Tag.id).in_(identities),
                )
            )
            statements.append(statement)
    if not statements:
        return select(
            literal("").label("source_type"),
            literal(0).label("source_id"),
            literal("").label("target_type"),
            literal(0).label("target_id"),
        ).where(literal(False))
    combined = union_all(*statements).subquery()
    return select(
        *(
            combined.c[index].label(label)
            for index, label in enumerate(
                ("source_type", "source_id", "target_type", "target_id")
            )
        )
    )


def inheritance_edges(
    db: Session, frontier: set[Target], *, reverse: bool
) -> list[tuple[Target, Target]]:
    # Bounded in-memory explanations retain the established frontier limits and query count.
    rows = db.execute(
        inheritance_edge_query(frontier, reverse=reverse).limit(MAX_EDGES + 1)
    )
    return [
        (
            Target(target_type=source_type, target_id=source_id),
            Target(target_type=target_type, target_id=target_id),
        )
        for source_type, source_id, target_type, target_id in rows
    ]


def delete_for_targets(db: Session, kind: Kind, identities: list[int]) -> None:
    # Existing deletion workflows own the surrounding target lock, audit actor and transaction.
    if identities:
        db.execute(
            delete(Assignment).where(
                Assignment.target_type == kind.value,
                Assignment.target_id.in_(identities),
            )
        )


def target_summaries(
    db: Session, targets: set[Target], actor: User
) -> dict[Target, ClassificationTargetSummary]:
    # One bounded projection supplies only readable names and hierarchy types for inheritance links.
    statements: list[Select] = []
    for kind, model in MODELS.items():
        identities = [row.target_id for row in targets if row.target_type == kind]
        if not identities:
            continue
        name = (
            func.coalesce(func.nullif(func.trim(Asset.display_name), ""), Asset.name)
            if kind == Kind.DATA_ASSET
            else func.concat(
                BusinessTerm.name, " · ", func.coalesce(Domain.name, "Enterprise")
            )
            if kind == Kind.CRITICAL_DATA_ELEMENT
            else model.name
        )
        statement = select(
            literal(kind.value),
            model.id,
            # Normalize readable projections without rewriting stored names.
            name.collate("marketplace_ai_ci"),
            AssetType.code if kind == Kind.DATA_ASSET else literal(None),
        ).select_from(model)
        if kind == Kind.DATA_ASSET:
            statement = statement.join(AssetType, AssetType.id == Asset.asset_type_id)
        elif kind == Kind.CRITICAL_DATA_ELEMENT:
            # The same Term can have several independent designations; source labels must identify their scope.
            statement = statement.join(
                BusinessTerm, BusinessTerm.id == CDE.business_term_id
            ).outerjoin(Domain, Domain.id == CDE.data_domain_id)
        statements.append(
            statement.where(
                model.id.in_(identities), model.id.in_(target_query(kind, actor))
            )
        )
    if not statements:
        return {}
    return {
        Target(target_type=kind, target_id=identity): ClassificationTargetSummary(
            target_type=kind,
            target_id=identity,
            target_name=name,
            asset_type=asset_type,
        )
        for kind, identity, name, asset_type in db.execute(union_all(*statements))
    }
