"""SQL confidentiality discovery using the engine's shared five-rule edge relation."""

from typing import Literal

from pydantic import BaseModel
from sqlalchemy import (
    BigInteger,
    ColumnElement,
    DateTime,
    String,
    and_,
    case,
    func,
    literal,
    or_,
    select,
    union_all,
)
from sqlalchemy.orm import Session, aliased

from app.classifications import repository as repo
from app.classifications.definitions import CLASSIFICATIONS
from app.classifications.definitions import ClassificationTargetType as Kind
from app.classifications.model import (
    Classification,
)
from app.classifications.model import (
    ClassificationAssignment as Assignment,
)
from app.classifications.schemas import (
    ClassificationDiscoveryFilters,
    ClassificationStatistic,
)
from app.core.database.types import String as CatalogueString
from app.critical_data_elements.enums import Criticality
from app.search.schemas import (
    CatalogueResultItem,
    SearchCounts,
    SearchFacets,
    SearchFilterOption,
    SearchStatusOption,
)
from app.search.service import classification_catalogue_statements
from app.tags.models import Tag
from app.tags.targets import visible_targets
from app.users.model import User


class ClassifiedResultItem(CatalogueResultItem):
    # Search keeps its own input vocabulary; only this discovery response includes Tags.
    entity_type: Literal["data_asset", "data_product", "critical_data_element", "tag"]
    effective_classification: str
    direct_classification: str | None
    is_inherited: bool
    criticality: Criticality | None = None


class ClassificationDiscoveryCounts(SearchCounts):
    # Existing grouped tabs retain their shared count structure with one additional category.
    tags: int = 0


class ClassificationDiscoveryFacets(SearchFacets):
    # Asset types are relevant only to confidentiality's technical metadata results.
    asset_types: list[SearchStatusOption]


class ClassificationDiscoveryPage(BaseModel):
    # Results, accessible totals and facets are computed against the same effective relation.
    query: str
    total: int
    counts: ClassificationDiscoveryCounts
    results: list[ClassifiedResultItem]
    facets: ClassificationDiscoveryFacets


def effective_relation():
    # Anonymous CTE names let independent approved projections compose safely in one query.
    # Each reachable state contains only identity, rank and origin kind, so duplicate paths collapse in SQL.
    # At most eight states per entity exist: four ranks, each direct or inherited. No path strings grow.
    valid = or_(
        *(
            and_(
                Assignment.target_type == kind.value,
                Assignment.target_id.in_(select(model.id)),
            )
            for kind, model in repo.MODELS.items()
        )
    )
    reachable = (
        select(
            # Inherited kinds use unbounded text; match that type from the initial assignments.
            Assignment.target_type.cast(CatalogueString).label("target_type"),
            Assignment.target_id.label("target_id"),
            Classification.rank.label("rank"),
            literal(0).label("inherited"),
        )
        .join(Classification, Classification.id == Assignment.classification_id)
        .where(valid)
        .cte(recursive=True)
    )
    edges = repo.inheritance_edge_query(None, reverse=False).cte()
    step = (
        select(edges.c.target_type, edges.c.target_id, reachable.c.rank, literal(1))
        .select_from(reachable)
        .join(
            edges,
            and_(
                edges.c.source_type == reachable.c.target_type,
                edges.c.source_id == reachable.c.target_id,
            ),
        )
    )
    reachable = reachable.union(step)
    highest = (
        select(
            reachable.c.target_type,
            reachable.c.target_id,
            func.max(reachable.c.rank).label("rank"),
        )
        .group_by(reachable.c.target_type, reachable.c.target_id)
        .cte()
    )
    # Inheritance contributes only when an external origin reaches the winning rank, matching the explanation engine.
    return (
        select(
            highest.c.target_type,
            highest.c.target_id,
            highest.c.rank,
            func.max(reachable.c.inherited).label("is_inherited"),
        )
        .join(
            reachable,
            and_(
                reachable.c.target_type == highest.c.target_type,
                reachable.c.target_id == highest.c.target_id,
                reachable.c.rank == highest.c.rank,
            ),
        )
        .group_by(highest.c.target_type, highest.c.target_id, highest.c.rank)
        .cte()
    )


def catalogue_relation(actor: User, effective):
    # Reuse Search's authorized summaries; hidden CDEs can contribute restriction without leaking identities or facets.
    statements = classification_catalogue_statements(actor)
    tag_columns = {
        "id": Tag.id,
        "title": Tag.name,
        "description": Tag.description,
        "status": case((Tag.is_active.is_(True), "active"), else_="inactive"),
        "updated_at": Tag.updated_at,
    }
    statements["tag"] = select(
        literal("tag").label("entity_type"),
        *(
            tag_columns.get(name, literal(None)).label(name)
            for name in CatalogueResultItem.model_fields
        ),
    ).select_from(Tag)
    projections = []
    for kind, statement in statements.items():
        # Resolve membership before building summaries, so unclassified catalogue rows never enter discovery work.
        statement = statement.where(
            repo.MODELS[Kind(kind.upper())].id.in_(
                select(effective.c.target_id).where(
                    effective.c.target_type == kind.upper()
                )
            )
        )
        row = statement.subquery()
        # Optional identities must stay numeric even when an entity kind has no value.
        columns = [
            row.c.entity_type,
            *(row.c[name] for name in CatalogueResultItem.model_fields),
        ]
        projections.append(
            select(
                literal(kind.upper()).label("target_type"),
                *(
                    column.cast(BigInteger).label(column.key)
                    if column.key in {"id", "domain_id", "source_system_id", "owner_id"}
                    else column.cast(DateTime).label(column.key)
                    if column.key == "updated_at"
                    else column.cast(CatalogueString)
                    .collate("marketplace_ai_ci")
                    .label(column.key)
                    for column in columns
                ),
            )
        )
    return union_all(*projections).cte("classification_catalogue")


def classified_relation(actor: User):
    # Orphaned assignments cannot surface because results start from the readable entity projection.
    effective = effective_relation()
    catalogue = catalogue_relation(actor, effective)
    direct_definition = aliased(Classification)
    return (
        select(
            *catalogue.c,
            effective.c.rank,
            effective.c.is_inherited,
            direct_definition.code.label("direct_classification"),
            direct_definition.rank.label("direct_rank"),
        )
        .join(
            effective,
            and_(
                effective.c.target_type == catalogue.c.target_type,
                effective.c.target_id == catalogue.c.id,
            ),
        )
        .outerjoin(
            Assignment,
            and_(
                Assignment.target_type == catalogue.c.target_type,
                Assignment.target_id == catalogue.c.id,
            ),
        )
        .outerjoin(
            direct_definition, direct_definition.id == Assignment.classification_id
        )
    ).cte("classification_readable")


def statistics(db: Session, actor: User) -> list[ClassificationStatistic]:
    # One grouped query counts each readable entity exactly once at its highest rank.
    rows = effective_relation()
    # Counts need authorized identities, not Search summaries or text matching across the entire catalogue.
    readable = or_(
        *(
            and_(
                rows.c.target_type == kind.value,
                rows.c.target_id.in_(
                    visible_targets(repo.TAG_TYPES[kind], actor, include_archived=False)
                    if kind in repo.TAG_TYPES
                    else repo.target_query(kind, actor)
                ),
            )
            for kind in repo.MODELS
        )
    )
    counts = dict(
        db.execute(
            select(rows.c.rank, func.count()).where(readable).group_by(rows.c.rank)
        ).all()
    )
    return [
        ClassificationStatistic.model_validate(
            {
                "id": row.id,
                "code": row.code,
                "name": row.name,
                "rank": row.rank,
                "description": row.description,
                "effective_count": counts.get(row.rank, 0),
            }
        )
        for row in db.scalars(select(Classification).order_by(Classification.rank))
    ]


def search(
    db: Session,
    actor: User,
    level: Classification,
    filters: ClassificationDiscoveryFilters,
) -> ClassificationDiscoveryPage:
    # Exact-rank matching prevents a lower direct assignment from placing an entity in the wrong effective list.
    rows = classified_relation(actor)
    conditions = [
        (rows.c.direct_rank if filters.mode == "direct" else rows.c.rank) == level.rank
    ]
    if filters.classification_origin == "direct":
        conditions.append(rows.c.direct_rank == rows.c.rank)
    elif filters.classification_origin == "inherited":
        conditions.append(rows.c.is_inherited == 1)
    if filters.search.strip():
        conditions.append(
            rows.c.title.icontains(filters.search.strip(), autoescape=True)
        )
    for values, column in (
        (filters.domain_ids, rows.c.domain_id),
        (filters.source_system_ids, rows.c.source_system_id),
        (filters.owner_ids, rows.c.owner_id),
    ):
        if values:
            conditions.append(column.in_(values))
    if filters.asset_types:
        conditions.extend(
            [
                rows.c.entity_type == "data_asset",
                rows.c.entity_subtype.in_(filters.asset_types),
            ]
        )
    matched = select(rows).where(*conditions).cte("classification_matches")
    # One aggregate query shares the recursive result across counts and all bounded facet dimensions.
    dimensions = [
        ("types", "entity_type", "entity_type"),
        ("domains", "domain_id", "domain_name"),
        ("sources", "source_system_id", "source_system_name"),
        ("owners", "owner_id", "owner_name"),
        ("asset_types", "entity_subtype", "entity_subtype"),
    ]
    aggregates = []
    for dimension, value, label in dimensions:
        statement = select(
            literal(dimension).label("dimension"),
            matched.c[value].cast(String).label("value"),
            func.max(matched.c[label]).label("label"),
            func.count().label("count"),
        ).where(matched.c[value].is_not(None))
        if dimension == "asset_types":
            statement = statement.where(matched.c.entity_type == "data_asset")
        aggregates.append(
            statement.group_by(matched.c[value])
            .order_by(func.max(matched.c[label]), matched.c[value])
            .limit(100)
        )
    summary = list(db.execute(union_all(*aggregates)))
    type_counts = {
        str(value): int(count)
        for dimension, value, _label, count in summary
        if dimension == "types"
    }
    counts = ClassificationDiscoveryCounts(
        data_assets=type_counts.get("data_asset", 0),
        data_products=type_counts.get("data_product", 0),
        critical_data_elements=type_counts.get("critical_data_element", 0),
        tags=type_counts.get("tag", 0),
        business_terms=0,
        domains=0,
        use_cases=0,
        glossaries=0,
        users=0,
    )
    selected = (
        [filters.entity_type]
        if filters.entity_type
        else (
            filters.content_types
            or ["data_asset", "data_product", "critical_data_element", "tag"]
        )
    )
    total = sum(type_counts.get(kind, 0) for kind in selected)
    ordering: list[ColumnElement] = (
        [
            matched.c.title.asc()
            if filters.sort == "name-asc"
            else matched.c.title.desc()
        ]
        if filters.sort.startswith("name-")
        else [matched.c.updated_at.desc()]
    )
    ordering.extend([matched.c.entity_type, matched.c.id])
    if filters.entity_type:
        statement = (
            select(matched)
            .where(matched.c.entity_type.in_(selected))
            .order_by(*ordering)
            .offset(filters.offset)
            .limit(filters.limit)
        )
    else:
        # All uses three previews per category, rather than fetching the full classified set into the API.
        numbered = (
            select(
                matched,
                func.row_number()
                .over(partition_by=matched.c.entity_type, order_by=ordering)
                .label("position"),
            )
            .where(matched.c.entity_type.in_(selected))
            .subquery()
        )
        statement = (
            select(numbered)
            .where(numbered.c.position <= 3)
            .order_by(numbered.c.entity_type, numbered.c.position)
        )
    codes = {item.rank: item.code for item in CLASSIFICATIONS}
    results = []
    for row in db.execute(statement).mappings():
        payload = {name: row[name] for name in CatalogueResultItem.model_fields}
        results.append(
            ClassifiedResultItem(
                **payload,
                entity_type=row["entity_type"],
                effective_classification=codes[row["rank"]],
                direct_classification=row["direct_classification"],
                is_inherited=bool(row["is_inherited"]),
                criticality=row["entity_subtype"]
                if row["entity_type"] == "critical_data_element"
                else None,
            )
        )

    def options(dimension: str) -> list[SearchFilterOption]:
        # Facets and their labels already passed the same read scope and exact-rank predicate.
        return [
            SearchFilterOption(id=int(value), label=str(label), count=int(count))
            for group, value, label, count in summary
            if group == dimension
        ]

    asset_types = [
        SearchStatusOption(value=str(value), count=int(count))
        for group, value, _label, count in summary
        if group == "asset_types"
    ]
    return ClassificationDiscoveryPage(
        query=filters.search,
        total=total,
        counts=counts,
        results=results,
        facets=ClassificationDiscoveryFacets(
            domains=options("domains"),
            source_systems=options("sources"),
            owners=options("owners"),
            statuses=[],
            asset_types=asset_types,
        ),
    )
