from collections.abc import Sequence
from typing import Literal, cast

from fastapi import HTTPException
from sqlalchemy import BigInteger, Integer, func, literal, select, union_all
from sqlalchemy.orm import Session
from sqlalchemy.sql import Select

from app.authorization.experience_access import guest_catalogue_available
from app.authorization.principal import AgentPrincipal, Principal
from app.core.database.types import String as CatalogueString
from app.search.queries import (
    SEARCHABLE_TERM_PROPERTY_NAMES as SEARCHABLE_TERM_PROPERTY_NAMES,
)
from app.search.queries import SearchContext, ranked_asset_page
from app.search.registry import COUNT_FIELDS as COUNT_FIELDS
from app.search.registry import ENTITY_TYPES as ENTITY_TYPES
from app.search.registry import SEARCH_REGISTRY, SearchFilter
from app.search.registry import STATUS_VALUES as STATUS_VALUES
from app.search.schemas import (
    SearchCounts,
    SearchEntityType,
    SearchFacets,
    SearchFilterOption,
    SearchResponse,
    SearchResultItem,
    SearchStatusOption,
)
from app.tags.authorization import require_enabled_user
from app.tags.entity_types import TagEntityType
from app.tags.models import TagAssignment
from app.tags.targets import TARGET_MODELS
from app.users.model import User

# Search callers share the OpenAPI content vocabulary and one registered catalogue.
EntityType = SearchEntityType
SearchPart = Literal["results", "summary"]
PREVIEW_SIZE = 3
FACET_LIMIT = 100


def _require_search_reader(user: Principal) -> None:
    # Service callers need the same enabled-human gate as HTTP; agents retain their checked grants.
    if not isinstance(user, AgentPrincipal):
        require_enabled_user(user)


def _statement(
    entity_type: EntityType,
    term: str,
    user: Principal,
    *,
    domain_ids: list[int] | None = None,
    application_domain_ids: list[int] | None = None,
    source_system_ids: list[int] | None = None,
    statuses: Sequence[str] | None = None,
    owner_ids: list[int] | None = None,
    glossary_ids: list[int] | None = None,
    linked_data_product_ids: list[int] | None = None,
    strategic_importances: Sequence[str] | None = None,
    strategic_drivers: Sequence[str] | None = None,
    include_synonyms: bool = False,
    global_discovery: bool = False,
    tag_id: int | None = None,
    catalogue_context: bool = False,
    ranked_asset_window: tuple[int, int] | None = None,
) -> Select | None:
    _require_search_reader(user)

    registration = SEARCH_REGISTRY.get(entity_type)
    if registration is None:
        raise HTTPException(422, "Unsupported search entity type")
    # Unsupported dimensions never silently broaden a search to another family.
    dimensions: dict[SearchFilter, object] = {
        "domain": domain_ids,
        "application_domain": application_domain_ids,
        "source_system": source_system_ids,
        "owner": owner_ids,
        "glossary": glossary_ids,
        "linked_data_product": linked_data_product_ids,
    }
    if any(
        value and not registration.supports(dimension, tagged=tag_id is not None)
        for dimension, value in dimensions.items()
    ):
        return None
    if statuses and not registration.statuses:
        return None
    applicable_statuses = tuple(
        value for value in (statuses or ()) if value in registration.statuses
    )
    if statuses and not applicable_statuses:
        return None
    if tag_id is not None and not registration.taggable:
        return None
    context = SearchContext(
        entity_type=entity_type,
        term=term,
        user=user,
        domain_ids=domain_ids or (),
        application_domain_ids=application_domain_ids or (),
        source_system_ids=source_system_ids or (),
        statuses=applicable_statuses,
        owner_ids=owner_ids or (),
        glossary_ids=glossary_ids or (),
        linked_data_product_ids=linked_data_product_ids or (),
        strategic_importances=strategic_importances,
        strategic_drivers=strategic_drivers,
        include_synonyms=include_synonyms,
        global_discovery=global_discovery,
        tag_id=tag_id,
        catalogue_context=catalogue_context,
    )
    if ranked_asset_window is not None:
        # Ordinary Asset results can hydrate after paging the same checked search scope.
        offset, limit = ranked_asset_window
        page = ranked_asset_page(context, offset=offset, limit=limit)
        return (
            page.where(guest_catalogue_available(entity_type))
            if isinstance(user, User) and user.role == "guest"
            else page
        )
    statement = registration.query_builder(context)
    if statement is None:
        return None

    if isinstance(user, User) and user.role == "guest":
        statement = statement.where(guest_catalogue_available(entity_type))

    if tag_id is not None:
        # Keep the permanent Tag constraint inside every result, count and facet query.
        model = TARGET_MODELS[TagEntityType(entity_type)]
        statement = statement.where(
            select(TagAssignment.id)
            .where(
                TagAssignment.tag_id == tag_id,
                TagAssignment.entity_type == entity_type,
                TagAssignment.entity_id == model.id,
            )
            .exists()
        )
    return statement


def _facet_options(
    db: Session,
    statement_factory,
    entity_types: tuple[EntityType, ...],
    column_name: str,
) -> list[SearchFilterOption]:
    facet_queries = []
    for entity_type in entity_types:
        statement = statement_factory(entity_type)
        if statement is None:
            continue
        subquery = statement.order_by(None).subquery()
        column = getattr(subquery.c, column_name)
        label_name = {
            "domain_id": "domain_name",
            "application_domain_id": "application_domain_name",
            "source_system_id": "source_system_name",
            "owner_id": "owner_name",
        }[column_name]
        label = getattr(subquery.c, label_name)
        # A family with no facet value must still contribute the same identity and label types.
        facet_queries.append(
            select(
                column.cast(BigInteger).label("id"),
                label.cast(CatalogueString).collate("marketplace_ai_ci").label("label"),
            ).where(column.is_not(None))
        )
    if not facet_queries:
        return []
    combined = union_all(*facet_queries).subquery()
    return [
        SearchFilterOption(id=int(identifier), label=str(label), count=int(count))
        for identifier, label, count in db.execute(
            select(combined.c.id, func.max(combined.c.label), func.count())
            .group_by(combined.c.id)
            .order_by(func.max(combined.c.label), combined.c.id)
            .limit(FACET_LIMIT)
        ).all()
    ]


def _status_options(db: Session, statement: Select | None) -> list[SearchStatusOption]:
    if statement is None:
        return []
    subquery = statement.order_by(None).subquery()
    return [
        SearchStatusOption(value=str(value), count=int(count))
        for value, count in db.execute(
            select(subquery.c.status, func.count())
            .where(subquery.c.status.is_not(None))
            .group_by(subquery.c.status)
            .order_by(subquery.c.status)
        ).all()
    ]


def search_marketplace(
    db: Session,
    user: Principal,
    query: str,
    *,
    entity_type: EntityType | None = None,
    content_types: list[EntityType] | None = None,
    domain_ids: list[int] | None = None,
    application_domain_ids: list[int] | None = None,
    source_system_ids: list[int] | None = None,
    statuses: Sequence[str] | None = None,
    owner_ids: list[int] | None = None,
    glossary_ids: list[int] | None = None,
    linked_data_product_ids: list[int] | None = None,
    strategic_importances: Sequence[str] | None = None,
    strategic_drivers: Sequence[str] | None = None,
    include_synonyms: bool = False,
    offset: int = 0,
    limit: int = 20,
    tag_id: int | None = None,
    part: SearchPart | None = None,
) -> SearchResponse:
    _require_search_reader(user)
    # Strategic filters belong only to Use Cases; never silently broaden to other catalogue kinds.
    if (strategic_importances or strategic_drivers) and (
        entity_type is None or not SEARCH_REGISTRY[entity_type].supports("strategy")
    ):
        raise HTTPException(422, "Strategic filters require Use Case content type")
    if tag_id is not None:
        # Alternate application callers must receive the same definition and enabled-reader checks as HTTP.
        from app.tags.service import get_tag

        if not isinstance(user, User):
            raise HTTPException(403, "An enabled Marketplace user is required")
        get_tag(db, user, tag_id)
    term = query.strip()
    if not term and tag_id is None:
        raise HTTPException(status_code=422, detail="Search query cannot be empty")
    if statuses and (entity_type is None or entity_type not in STATUS_VALUES):
        raise HTTPException(
            status_code=422,
            detail="Status filters require a content type with lifecycle statuses",
        )
    if statuses and entity_type is not None:
        if any(value not in STATUS_VALUES[entity_type] for value in statuses):
            raise HTTPException(
                status_code=422, detail="Invalid status for content type"
            )

    # Tag discovery shares the search engine but only includes supported assignment targets.
    available_types: tuple[EntityType, ...] = tuple(
        kind
        for kind in ENTITY_TYPES
        if tag_id is None or SEARCH_REGISTRY[kind].taggable
    )
    if (
        tag_id is not None
        and entity_type is not None
        and entity_type not in available_types
    ):
        raise HTTPException(422, "Unsupported Tag entity type")
    normalized_content_types = list(dict.fromkeys(content_types or []))
    counts: dict[EntityType, int] = dict.fromkeys(ENTITY_TYPES, 0)

    def make_statement(
        kind: EntityType,
        *,
        without_domain: bool = False,
        without_application_domain: bool = False,
        without_source: bool = False,
        without_status: bool = False,
        without_owner: bool = False,
        ranked_asset_window: tuple[int, int] | None = None,
    ) -> Select | None:
        return _statement(
            kind,
            term,
            user,
            domain_ids=[] if without_domain else domain_ids,
            application_domain_ids=[]
            if without_application_domain
            else application_domain_ids,
            source_system_ids=[] if without_source else source_system_ids,
            statuses=[] if without_status else statuses,
            owner_ids=[] if without_owner else owner_ids,
            glossary_ids=glossary_ids,
            linked_data_product_ids=linked_data_product_ids,
            strategic_importances=strategic_importances,
            strategic_drivers=strategic_drivers,
            include_synonyms=include_synonyms,
            tag_id=tag_id,
            ranked_asset_window=ranked_asset_window,
        )

    count_queries: list[Select[str, int]] = []
    for kind in available_types if part != "results" else ():
        statement = make_statement(kind)
        if statement is None:
            counts[kind] = 0
            continue
        count_queries.append(
            select(
                literal(kind).label("entity_type"),
                func.count().label("total"),
            ).select_from(statement.order_by(None).subquery())
        )
    if count_queries:
        # Inapplicable combined filters yield an empty result instead of an invalid empty SQL union.
        for kind, total in db.execute(union_all(*count_queries)).all():
            counts[cast(EntityType, kind)] = int(total)

    visible_types: list[EntityType]
    if entity_type is not None:
        visible_types = [entity_type]
    else:
        visible_types = [
            kind
            for kind in available_types
            if not normalized_content_types or kind in normalized_content_types
        ]
    if isinstance(user, AgentPrincipal):
        visible_types = [kind for kind in visible_types if kind != "user"]
        counts["user"] = 0

    results: list[SearchResultItem] = []
    for kind in visible_types if part != "summary" else ():
        use_ranked_asset_page = kind == "data_asset" and tag_id is None
        statement = make_statement(
            kind,
            ranked_asset_window=(
                (0, PREVIEW_SIZE) if entity_type is None else (offset, limit)
            )
            if use_ranked_asset_page
            else None,
        )
        if statement is None:
            continue
        if use_ranked_asset_page:
            # Asset search ranks the matching IDs first, then hydrates just the visible page.
            rows = db.execute(statement).mappings()
        elif entity_type is None:
            subquery = statement.subquery()
            rows = db.execute(
                select(subquery)
                .order_by(
                    *(
                        (subquery.c.updated_at.desc(), subquery.c.id.desc())
                        if tag_id is not None
                        else (subquery.c.relevance, subquery.c.title, subquery.c.id)
                    ),
                )
                .limit(PREVIEW_SIZE)
            ).mappings()
        else:
            subquery = statement.subquery()
            rows = db.execute(
                select(subquery)
                .order_by(
                    *(
                        (subquery.c.updated_at.desc(), subquery.c.id.desc())
                        if tag_id is not None
                        else (subquery.c.relevance, subquery.c.title, subquery.c.id)
                    ),
                )
                .offset(offset)
                .limit(limit)
            ).mappings()
        results.extend(
            SearchResultItem.model_validate(dict(row) | {"entity_type": kind})
            for row in rows
        )

    if part == "results":
        # The first response frame exposes rows only; exact totals and facets follow.
        return SearchResponse(
            query=term,
            total=0,
            counts=SearchCounts(**{COUNT_FIELDS[kind]: 0 for kind in ENTITY_TYPES}),
            results=results,
            facets=SearchFacets(domains=[], source_systems=[], owners=[], statuses=[]),
        )

    facet_types: tuple[EntityType, ...] = tuple(
        kind
        for kind in available_types
        if (not isinstance(user, AgentPrincipal) or kind != "user")
        and (tag_id is None or kind in visible_types)
    )
    domains = _facet_options(
        db,
        lambda kind: make_statement(kind, without_domain=True),
        tuple(
            kind
            for kind in facet_types
            if SEARCH_REGISTRY[kind].supports("domain", tagged=tag_id is not None)
        ),
        "domain_id",
    )
    # Facets reuse publication and read restrictions, removing only their own selected filter.
    application_domains = _facet_options(
        db,
        lambda kind: make_statement(kind, without_application_domain=True),
        tuple(
            kind
            for kind in facet_types
            if SEARCH_REGISTRY[kind].supports("application_domain")
        ),
        "application_domain_id",
    )
    source_systems = _facet_options(
        db,
        lambda kind: make_statement(kind, without_source=True),
        tuple(
            kind
            for kind in facet_types
            if SEARCH_REGISTRY[kind].supports("source_system")
        ),
        "source_system_id",
    )
    owners = _facet_options(
        db,
        lambda kind: make_statement(kind, without_owner=True),
        tuple(kind for kind in facet_types if SEARCH_REGISTRY[kind].supports("owner")),
        "owner_id",
    )
    statuses_facets = (
        _status_options(db, make_statement(entity_type, without_status=True))
        if entity_type is not None and entity_type in STATUS_VALUES
        else []
    )

    selected_count = (
        counts[entity_type]
        if entity_type is not None
        else sum(counts[kind] for kind in visible_types)
    )
    return SearchResponse(
        query=term,
        total=selected_count,
        counts=SearchCounts(
            **{COUNT_FIELDS[kind]: count for kind, count in counts.items()}
        ),
        results=results,
        facets=SearchFacets(
            application_domains=application_domains,
            domains=domains,
            source_systems=source_systems,
            owners=owners,
            statuses=statuses_facets,
        ),
    )


def classification_catalogue_statements(actor: User) -> dict[str, Select]:
    # Reuse catalogue joins, lifecycle exclusions and read scope without enabling Tags in ordinary Search.
    statements: dict[str, Select] = {}
    for kind in ("data_asset", "data_product", "critical_data_element"):
        statement = _statement(
            cast(EntityType, kind), "", actor, catalogue_context=True
        )
        assert statement is not None
        statements[kind] = statement
    return statements


def search_suggestions(
    db: Session,
    user: Principal,
    query: str,
    *,
    entity_type: EntityType | None = None,
    limit: int = 4,
    domain_ids: list[int] | None = None,
    application_domain_ids: list[int] | None = None,
) -> list[SearchResultItem]:
    _require_search_reader(user)
    # Reuse the catalogue's visibility and relevance expressions, with one global result budget.
    term = query.strip()
    if len("".join(term.split())) < 2:
        return []
    statements = []
    for kind in (entity_type,) if entity_type else ENTITY_TYPES:
        if isinstance(user, AgentPrincipal) and kind == "user":
            continue
        statement = _statement(
            kind,
            term,
            user,
            domain_ids=domain_ids,
            application_domain_ids=application_domain_ids,
        )
        if statement is not None:
            # Missing optional identities must stay numeric across every suggestion family.
            source = statement.subquery()
            statements.append(
                select(
                    *(
                        column.cast(BigInteger).label(column.key)
                        if column.key in {"id", "logical_model_id", "domain_id"}
                        else column.cast(Integer).label(column.key)
                        if column.key == "relevance"
                        else column.cast(CatalogueString)
                        .collate("marketplace_ai_ci")
                        .label(column.key)
                        for column in (
                            source.c.entity_type,
                            source.c.entity_subtype,
                            source.c.id,
                            source.c.title,
                            source.c.description,
                            source.c.subtitle,
                            source.c.logical_model_id,
                            source.c.domain_id,
                            source.c.domain_name,
                            source.c.relevance,
                        )
                    )
                )
            )
    if not statements:
        return []
    combined = union_all(*statements).subquery()
    rows = db.execute(
        select(combined)
        .order_by(
            combined.c.relevance,
            combined.c.title,
            combined.c.entity_type,
            combined.c.id,
        )
        .limit(limit)
    ).mappings()
    return [SearchResultItem.model_validate(dict(row)) for row in rows]
