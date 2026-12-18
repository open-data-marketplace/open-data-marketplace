"""Marketplace discovery operations shared by MCP tool adapters."""

from collections import deque
from collections.abc import Callable, Iterable, Sequence
from contextlib import nullcontext
from dataclasses import dataclass
from typing import Literal
from urllib.parse import quote
from uuid import UUID

from fastapi import HTTPException
from sqlalchemy import func, or_, select
from sqlalchemy.orm import Session, joinedload, raiseload

import app.assets.lineage_service as lineage_service
import app.assets.relationship_service as asset_relationship_service
import app.assets.service as asset_service
import app.business_terms.service as business_term_service
import app.data_management_maturity.service as maturity_service
import app.data_products.service as data_product_service
import app.glossaries.service as glossary_service
import app.relationships.service as term_relationship_service
import app.search.service as search_service
import app.use_cases.service as use_case_service
from app.assets.lineage_schemas import LineageGraphResponse
from app.assets.model import Asset, AssetRelationshipType, AssetType
from app.assets.ownership_service import resolve_ownership
from app.assets.schemas import AssetTypeSummary
from app.authorization import policy
from app.authorization.agent_scope import scoped_agent_session
from app.authorization.authentication import resolve_principal
from app.authorization.contribution_capabilities import availability
from app.authorization.contribution_catalogue import ContributionSubject
from app.authorization.principal import AgentPrincipal, Principal
from app.business_terms import asset_mapping_service
from app.business_terms.models.revision import (
    BusinessTermRevision,
    BusinessTermRevisionProperty,
)
from app.business_terms.models.term import BusinessTerm
from app.business_values.model import BusinessValue
from app.business_values.schemas import BusinessValueResponse
from app.core.database.expressions import catalogue_text
from app.core.database.session import SessionLocal
from app.core.security import read_session_token
from app.critical_data_elements.enums import CDEStatus, Criticality
from app.critical_data_elements.model import CriticalDataElement
from app.data_products.model import (
    DataProduct,
    DataProductAsset,
    DataProductBusinessTerm,
    DataProductUseCase,
)
from app.data_products.schemas import DataProductBusinessTermResponse
from app.data_use_contracts import access_request_service
from app.data_use_contracts.access_request_schemas import (
    AccessRequestResult,
    RequestDataProductAccessInput,
)
from app.domains.model import Domain
from app.external_agents.permissions import (
    API_POLICY_TOOLS,
    CALLER_READ_TOOLS,
    GLOBAL_READ_TOOLS,
    granted_tool_names,
    require_tool,
)
from app.glossaries.model import Glossary
from app.glossaries.repository import restrict_to_visible
from app.mcp import mutations
from app.mcp.audit import CallerSnapshot, invocation_log, snapshot
from app.mcp.config import settings
from app.mcp.schemas import (
    AssetProductExpansion,
    AssetSearchDataProduct,
    AssetSearchItem,
    BusinessTermDetail,
    BusinessTermSummary,
    CreateUseCaseResponse,
    CriticalDataElementSearchItem,
    DataProductDetail,
    DataProductSummary,
    EntityReference,
    EntityReferenceType,
    GetLineageInput,
    GlossaryContextResponse,
    GlossaryTermContext,
    McpEntityType,
    OwnerSummary,
    PaginationMetadata,
    RelatedEntitiesResponse,
    RelationshipEdge,
    RelationshipMetadata,
    RelationshipNode,
    SearchAssetsInput,
    SearchAssetsResponse,
    SearchBusinessTermsInput,
    SearchBusinessTermsResponse,
    SearchCriticalDataElementsInput,
    SearchCriticalDataElementsResponse,
    SearchDataProductsInput,
    SearchDataProductsResponse,
    SearchSourceSystemsInput,
    SearchSourceSystemsResponse,
    SearchUseCasesInput,
    SearchUseCasesResponse,
    SourceSystemSearchItem,
    TraversalDirection,
    UseCaseDetail,
    UseCaseSummary,
)
from app.relationships.models.relationship_type import RelationshipType
from app.search.schemas import SearchResultItem
from app.source_systems.model import SourceSystem
from app.source_systems.schemas import SourceSystemSummary
from app.use_cases.model import UseCase, UseCaseBusinessTerm
from app.use_cases.schemas import UseCaseResponse, UseCaseWrite
from app.use_cases.strategic_schemas import StrategicAssessmentResponse
from app.users.model import User

_DETAIL_ROUTES = {
    "data_product": "products",
    "use_case": "use-cases",
    "business_term": "business-terms",
    "glossary": "glossary",
    "data_asset": "assets",
    "domain": "domains",
    "source_system": "source-systems",
    "critical_data_element": "critical-data-elements",
}
_SYNONYM_PROPERTY_NAMES = {
    "synonym",
    "synonyms",
    "abbreviation",
    "abbreviations",
    "acronym",
    "acronyms",
    "alternative name",
    "alternative names",
}


def marketplace_url(entity_type: EntityReferenceType, entity_id: int) -> str:
    """Link an entity to the same detail fragment used by the Marketplace UI."""
    fragment = f"#{_DETAIL_ROUTES[entity_type]}/{quote(str(entity_id), safe='')}"
    return (
        f"{settings.marketplace_base_url.rstrip('/')}/{fragment}"
        if settings.marketplace_base_url
        else fragment
    )


def _display_name(user: User) -> str:
    return (
        " ".join(part for part in (user.firstname, user.lastname) if part).strip()
        or user.username
    )


def _reference(
    entity_type: EntityReferenceType,
    entity_id: int,
    name: str,
    description: str | None,
    db: Session,
    domain_id: int | None = None,
) -> EntityReference:
    domain = db.get(Domain, domain_id) if domain_id is not None else None
    return EntityReference(
        id=entity_id,
        entity_type=entity_type,
        name=name,
        description=description,
        domain_id=domain_id,
        domain_name=domain.name if domain is not None else None,
        url=marketplace_url(entity_type, entity_id),
    )


def _pagination(query_result, offset: int, limit: int) -> PaginationMetadata:
    returned = len(query_result.results)
    return PaginationMetadata(
        offset=offset,
        limit=limit,
        returned=returned,
        total=query_result.total,
        has_more=offset + returned < query_result.total,
    )


def _validate_discovery_bounds(
    query: str,
    limit: int,
    filters: dict[str, Sequence[object] | None],
) -> None:
    if not query.strip() or len(query) > settings.max_query_length:
        raise HTTPException(status_code=422, detail="Invalid discovery query")
    if not 1 <= limit <= settings.max_search_limit:
        raise HTTPException(status_code=422, detail="Invalid discovery limit")
    if any(
        values is not None and len(values) > settings.max_filter_list_length
        for values in filters.values()
    ):
        raise HTTPException(status_code=422, detail="Too many discovery filters")


def _term_reference(term_id: int, db: Session, actor: Principal) -> EntityReference:
    term = business_term_service.readable_term(db, term_id, actor)
    glossary = glossary_service.get_readable_glossary(db, term.glossary_id, actor)
    return _reference(
        "business_term",
        term.id,
        term.name,
        term.definition,
        db,
        glossary.domain_id,
    )


def _product_summary(
    product: DataProduct, owner: User, domain: Domain | None
) -> DataProductSummary:
    reference = EntityReference(
        entity_type="data_product",
        id=product.id,
        name=product.name,
        description=product.definition,
        domain_id=product.domain_id,
        domain_name=domain.name if domain is not None else None,
        url=marketplace_url("data_product", product.id),
    )
    return DataProductSummary(
        **reference.model_dump(),
        family_id=product.family_id,
        family_public_id=product.family_public_id,
        major_version=product.major_version,
        predecessor_id=product.predecessor_id,
        publication_method=product.publication_method,
        current_published_version=product.current_published_version,
        status=product.status,
        product_type=product.type,
        owner=OwnerSummary(user_id=owner.id, display_name=_display_name(owner)),
    )


def _use_case_summary(
    item: SearchResultItem,
    db: Session,
    actor: Principal,
    use_case: UseCase | None = None,
) -> UseCaseSummary:
    use_case = use_case or use_case_service.read_use_case(item.id, db, actor)
    owner = db.get(User, use_case.use_case_owner_id)
    if owner is None:
        raise HTTPException(status_code=404, detail="Use case not found")
    reference = _reference(
        "use_case",
        use_case.id,
        use_case.name,
        use_case.description,
        db,
        use_case.domain_id,
    )
    linked_products = _linked_products_for_use_case(use_case.id, db)
    business_values, truncated = _business_values_for_use_case(use_case.id, db)
    return UseCaseSummary(
        **reference.model_dump(),
        **StrategicAssessmentResponse.model_validate(use_case).model_dump(),
        business_objective=use_case.business_objective,
        status=use_case.status,
        owner=OwnerSummary(user_id=owner.id, display_name=_display_name(owner)),
        linked_data_products=linked_products,
        business_values=business_values,
        business_values_truncated=truncated,
    )


def _term_synonyms(terms: Sequence[BusinessTerm], db: Session) -> dict[int, list[str]]:
    # References can share a concept. Read its published revision once, falling
    # back to the working revision only when there is no publication.
    revisions = {}
    for term in terms:
        concept = term.effective_concept
        revision_id = concept.published_revision_id or concept.working_revision_id
        if revision_id is not None:
            revisions[term.id] = revision_id
    if not revisions:
        return {}

    # Preserve the revision's own ordinal order, including repeated values.
    prop = BusinessTermRevisionProperty
    grouped: dict[int, list[str]] = {}
    for revision_id, value in db.execute(
        select(prop.revision_id, prop.value)
        .where(
            prop.revision_id.in_(set(revisions.values())),
            func.lower(prop.name).in_(_SYNONYM_PROPERTY_NAMES),
        )
        .order_by(prop.revision_id, prop.ordinal)
    ):
        grouped.setdefault(revision_id, []).append(value)
    return {
        identity: grouped.get(revision, []) for identity, revision in revisions.items()
    }


def _term_page(
    items: Sequence[SearchResultItem], db: Session, actor: Principal
) -> list[tuple[business_term_service.ReadableTerm, list[str]]]:
    # Only hydrate properties after every hit has passed current read checks.
    page = business_term_service.readable_term_page(
        db, [item.id for item in items], actor
    )
    synonyms = _term_synonyms([entry.term for entry in page], db)
    return [(entry, synonyms.get(entry.term.id, [])) for entry in page]


def _term_summary(
    entry: business_term_service.ReadableTerm, synonyms: list[str]
) -> BusinessTermSummary:
    # Keep the local Glossary and Domain alongside the effective owner.
    term, glossary, domain, owner = (
        entry.term,
        entry.glossary,
        entry.domain,
        entry.owner,
    )
    return BusinessTermSummary(
        id=term.id,
        entity_type="business_term",
        name=term.name,
        description=term.definition,
        domain_id=glossary.domain_id,
        domain_name=domain.name if domain is not None else None,
        url=marketplace_url("business_term", term.id),
        glossary_id=glossary.id,
        glossary_name=glossary.name,
        status=term.status,
        synonyms=synonyms,
        owner=OwnerSummary(user_id=owner.id, display_name=_display_name(owner)),
    )


def search_data_products(
    data: SearchDataProductsInput, db: Session, actor: Principal
) -> SearchDataProductsResponse:
    _validate_discovery_bounds(
        data.query,
        data.limit,
        {
            "domain_ids": data.domain_ids,
            "owner_ids": data.owner_ids,
            "statuses": data.statuses,
        },
    )
    result = search_service.search_marketplace(
        db,
        actor,
        data.query,
        entity_type="data_product",
        domain_ids=data.domain_ids,
        owner_ids=data.owner_ids,
        statuses=data.statuses,
        offset=data.offset,
        limit=data.limit,
    )
    products = data_product_service.read_data_product_summaries(
        [item.id for item in result.results], db
    )
    return SearchDataProductsResponse(
        query=result.query,
        items=[_product_summary(*products[item.id]) for item in result.results],
        pagination=_pagination(result, data.offset, data.limit),
        filters_applied={
            key: value
            for key, value in {
                "domain_ids": data.domain_ids,
                "owner_ids": data.owner_ids,
                "statuses": data.statuses,
            }.items()
            if value is not None
        },
    )


def _relationship_metadata(
    *,
    included: bool,
    returned: int,
    total: int | None,
    offset: int,
    limit: int,
    filtered: bool,
) -> RelationshipMetadata:
    """Disclose authorized page completeness without disclosing hidden relationship existence."""
    more = offset + returned < total if included and total is not None else None
    return RelationshipMetadata(
        included=included,
        complete=(offset == 0 and not more) if included else None,
        returned=returned,
        total=total if included else None,
        offset=offset,
        limit=limit,
        has_more=more,
        next_offset=offset + returned if more else None,
        authorization_filtered=filtered,
        inaccessible_records="not_disclosed" if filtered else "none",
    )


def get_data_product(
    product_id: int,
    relationship_limit: int,
    include_relationships: bool,
    include_owners: bool,
    include_business_terms: bool,
    include_data_assets: bool,
    db: Session,
    actor: Principal,
    *,
    use_cases_offset: int = 0,
    business_terms_offset: int = 0,
    data_assets_offset: int = 0,
) -> DataProductDetail:
    if not 1 <= relationship_limit <= settings.max_returned_relationships:
        raise HTTPException(status_code=422, detail="Invalid relationship limit")
    product = data_product_service.get_data_product_or_404(product_id, db)
    if min(use_cases_offset, business_terms_offset, data_assets_offset) < 0:
        raise HTTPException(422, "Invalid relationship offset")
    if isinstance(actor, AgentPrincipal) and product.domain_id != actor.domain_id:
        raise HTTPException(404, "Data product not found")
    owner = db.get(User, product.data_product_owner_id) if include_owners else None
    if include_owners and owner is None:
        raise HTTPException(status_code=404, detail="Data product not found")
    reference = _reference(
        "data_product",
        product.id,
        product.name,
        product.definition,
        db,
        product.domain_id,
    )
    use_cases, use_case_total = (
        data_product_service.list_use_case_page(
            product.id, db, actor, offset=use_cases_offset, limit=relationship_limit
        )
        if include_relationships
        else ([], 0)
    )
    assets = (
        data_product_service.list_linked_assets(
            product.id,
            db,
            search="",
            asset_type_id=None,
            source_system_id=None,
            status=None,
            offset=data_assets_offset,
            limit=relationship_limit,
        )
        if include_data_assets
        else None
    )
    terms, term_total = (
        data_product_service.list_business_term_link_page(
            product.id,
            db,
            actor,
            include_retired=False,
            limit=relationship_limit,
            offset=business_terms_offset,
        )
        if include_business_terms
        else ([], 0)
    )
    return DataProductDetail(
        **reference.model_dump(),
        family_id=product.family_id,
        family_public_id=product.family_public_id,
        major_version=product.major_version,
        predecessor_id=product.predecessor_id,
        publication_method=product.publication_method,
        current_published_version=product.current_published_version,
        status=product.status,
        product_type=product.type,
        owner=(
            OwnerSummary(user_id=owner.id, display_name=_display_name(owner))
            if owner is not None
            else None
        ),
        update_frequency=product.update_frequency,
        certification_status=product.certification_status,
        linked_use_cases_meta=_relationship_metadata(
            included=include_relationships,
            returned=len(use_cases),
            total=use_case_total,
            offset=use_cases_offset,
            limit=relationship_limit,
            filtered=isinstance(actor, AgentPrincipal),
        ),
        linked_business_terms_meta=_relationship_metadata(
            included=include_business_terms,
            returned=len(terms),
            total=term_total,
            offset=business_terms_offset,
            limit=relationship_limit,
            filtered=not policy.is_admin(actor),
        ),
        linked_data_assets_meta=_relationship_metadata(
            included=include_data_assets,
            returned=len(assets.items) if assets else 0,
            total=assets.total if assets else None,
            offset=data_assets_offset,
            limit=relationship_limit,
            filtered=isinstance(actor, AgentPrincipal),
        ),
        linked_use_cases=[
            _reference(
                "use_case",
                case.id,
                case.name,
                case.description,
                db,
                case.domain_id,
            )
            for case in use_cases[:relationship_limit]
        ],
        linked_business_terms=[
            _term_reference(term.business_term_id, db, actor) for term in terms
        ],
        linked_data_assets=[
            _reference(
                "data_asset",
                linked.asset.id,
                linked.asset.display_name or linked.asset.name,
                linked.asset.description,
                db,
            )
            for linked in assets.items
        ]
        if assets is not None
        else [],
    )


def request_data_product_access(
    data: RequestDataProductAccessInput, db: Session, actor: Principal
) -> AccessRequestResult:
    """Prepare a review or submit its immutable scope without granting platform access."""
    if data.action == "prepare":
        assert data.information is not None
        response = access_request_service.prepare(
            data.information, data.request_key, db, actor
        )
    else:
        response = access_request_service.submit(data.request_key, db, actor)
    if settings.marketplace_base_url:
        base = settings.marketplace_base_url.rstrip("/") + "/"
        response = response.model_copy(
            update={
                "review_url": base + response.review_url,
                "contract_url": base + response.contract_url
                if response.contract_url
                else None,
            }
        )
    return response


def search_source_systems(
    data: SearchSourceSystemsInput, db: Session, actor: Principal
) -> SearchSourceSystemsResponse:
    """Signed-in readers share the Source systems API's catalogue visibility."""
    conditions = []
    if data.source_system_name is not None:
        conditions.append(
            SourceSystem.name.contains(data.source_system_name, autoescape=True)
        )
    if data.application_owner_name is not None:
        # Match the displayed full name or login; duplicate names remain separate results.
        full_name = func.trim(
            func.concat(
                func.coalesce(User.firstname, ""), " ", func.coalesce(User.lastname, "")
            )
        )
        conditions.append(
            or_(
                catalogue_text(full_name).contains(
                    data.application_owner_name, autoescape=True
                ),
                User.username.contains(data.application_owner_name, autoescape=True),
            )
        )
    owner_join = SourceSystem.application_owner_id == User.id
    total = (
        db.scalar(
            select(func.count())
            .select_from(SourceSystem)
            .outerjoin(User, owner_join)
            .where(*conditions)
        )
        or 0
    )
    # Counts include all recorded Assets, including missing or archived records, just like the API.
    counts = (
        select(Asset.source_system_id, func.count(Asset.id).label("asset_count"))
        .group_by(Asset.source_system_id)
        .subquery()
    )
    rows = db.execute(
        select(SourceSystem, User, func.coalesce(counts.c.asset_count, 0))
        .outerjoin(User, owner_join)
        .outerjoin(counts, counts.c.source_system_id == SourceSystem.id)
        .where(*conditions)
        .order_by(SourceSystem.name, SourceSystem.id)
        .offset(data.offset)
        .limit(data.limit)
    ).all()
    items = [
        SourceSystemSearchItem(
            id=system.id,
            code=system.code,
            name=system.name,
            source_type=system.source_type,
            description=system.description,
            environment=system.environment,
            is_active=system.is_active,
            application_owner=OwnerSummary(
                user_id=owner.id, display_name=_display_name(owner)
            )
            if owner
            else None,
            asset_count=int(count),
            created_at=system.created_at,
            updated_at=system.updated_at,
            url=marketplace_url("source_system", system.id),
        )
        for system, owner, count in rows
    ]
    return SearchSourceSystemsResponse(
        items=items,
        pagination=PaginationMetadata(
            offset=data.offset,
            limit=data.limit,
            returned=len(items),
            total=total,
            has_more=data.offset + len(items) < total,
        ),
        filters_applied=data.model_dump(exclude={"limit", "offset"}, exclude_none=True),
    )


def search_assets(
    data: SearchAssetsInput, db: Session, actor: Principal
) -> SearchAssetsResponse:
    """Authenticated catalogue readers share the Assets API's technical metadata visibility."""
    conditions = asset_service.asset_search_conditions(
        search=data.asset_name or "",
        source_system_ids=[data.source_system_id] if data.source_system_id else None,
    )
    # All supplied scopes intersect; ambiguous names remain visible as separate matches.
    if data.source_system_name is not None:
        conditions.append(
            Asset.source_system.has(
                SourceSystem.name.contains(data.source_system_name, autoescape=True)
            )
        )
    if data.asset_type is not None:
        conditions.append(Asset.asset_type.has(AssetType.code == data.asset_type))
    if data.data_product_id is not None or data.data_product_name is not None:
        products = select(DataProductAsset.asset_id).join(DataProduct)
        if data.data_product_id is not None:
            products = products.where(DataProduct.id == data.data_product_id)
        if data.data_product_name is not None:
            products = products.where(
                DataProduct.name.contains(data.data_product_name, autoescape=True)
            )
        conditions.append(Asset.id.in_(products))
    total = db.scalar(select(func.count()).select_from(Asset).where(*conditions)) or 0
    assets = list(
        db.scalars(
            select(Asset)
            .where(*conditions)
            .options(
                joinedload(Asset.asset_type),
                joinedload(Asset.source_system),
                raiseload(Asset.data_product_associations),
            )
            .order_by(Asset.name, Asset.id)
            .offset(data.offset)
            .limit(data.limit)
        )
    )
    pages = data_product_service.read_asset_product_pages(
        [asset.id for asset in assets],
        db,
        included=data.product_relationships.included,
        offset=data.product_relationships.offset,
        limit=data.product_relationships.limit,
    )
    items = [
        asset_metadata(
            asset,
            db,
            product_relationships=data.product_relationships,
            product_page=pages[asset.id],
            authorization_filtered=isinstance(actor, AgentPrincipal),
        )
        for asset in assets
    ]
    return SearchAssetsResponse(
        items=items,
        pagination=PaginationMetadata(
            offset=data.offset,
            limit=data.limit,
            returned=len(items),
            total=total,
            has_more=data.offset + len(items) < total,
        ),
        filters_applied=data.model_dump(exclude={"limit", "offset"}, exclude_none=True),
    )


def get_lineage(
    data: GetLineageInput, db: Session, actor: Principal
) -> LineageGraphResponse:
    """Authenticated readers share the technical lineage API's catalogue read policy."""
    graph = lineage_service.read_lineage(
        data.asset_id, db, direction=data.direction, depth=data.depth, level=data.level
    )
    return (
        graph.model_copy(
            update={"scope_limited": True, "scope_domain_id": actor.domain_id}
        )
        if isinstance(actor, AgentPrincipal)
        else graph
    )


def search_use_cases(
    data: SearchUseCasesInput, db: Session, actor: Principal
) -> SearchUseCasesResponse:
    _validate_discovery_bounds(
        data.query,
        data.limit,
        {
            "domain_ids": data.domain_ids,
            "owner_ids": data.owner_ids,
            "statuses": data.statuses,
            "strategic_importances": data.strategic_importances,
            "strategic_drivers": data.strategic_drivers,
            "linked_data_product_ids": data.linked_data_product_ids,
        },
    )
    result = search_service.search_marketplace(
        db,
        actor,
        data.query,
        entity_type="use_case",
        domain_ids=data.domain_ids,
        owner_ids=data.owner_ids,
        statuses=data.statuses,
        linked_data_product_ids=data.linked_data_product_ids,
        strategic_importances=data.strategic_importances,
        strategic_drivers=data.strategic_drivers,
        offset=data.offset,
        limit=data.limit,
    )
    # Load strategic associations for the bounded result page together, rather than once per result.
    cases = {
        row.id: row
        for row in db.scalars(
            select(UseCase).where(UseCase.id.in_([item.id for item in result.results]))
        )
    }
    return SearchUseCasesResponse(
        query=result.query,
        items=[
            _use_case_summary(item, db, actor, cases.get(item.id))
            for item in result.results
        ],
        pagination=_pagination(result, data.offset, data.limit),
        filters_applied={
            key: value
            for key, value in {
                "domain_ids": data.domain_ids,
                "owner_ids": data.owner_ids,
                "statuses": data.statuses,
                "strategic_importances": data.strategic_importances,
                "strategic_drivers": data.strategic_drivers,
                "linked_data_product_ids": data.linked_data_product_ids,
            }.items()
            if value is not None
        },
    )


def search_business_terms(
    data: SearchBusinessTermsInput, db: Session, actor: Principal
) -> SearchBusinessTermsResponse:
    _validate_discovery_bounds(
        data.query,
        data.limit,
        {
            "domain_ids": data.domain_ids,
            "glossary_ids": data.glossary_ids,
            "owner_ids": data.owner_ids,
            "statuses": data.statuses,
        },
    )
    result = search_service.search_marketplace(
        db,
        actor,
        data.query,
        entity_type="business_term",
        domain_ids=data.domain_ids,
        glossary_ids=data.glossary_ids,
        owner_ids=data.owner_ids,
        statuses=data.statuses,
        include_synonyms=data.include_synonyms,
        offset=data.offset,
        limit=data.limit,
    )
    return SearchBusinessTermsResponse(
        query=result.query,
        items=[
            _term_summary(entry, synonyms)
            for entry, synonyms in _term_page(result.results, db, actor)
        ],
        pagination=_pagination(result, data.offset, data.limit),
        filters_applied={
            key: value
            for key, value in {
                "domain_ids": data.domain_ids,
                "glossary_ids": data.glossary_ids,
                "owner_ids": data.owner_ids,
                "statuses": data.statuses,
                "include_synonyms": data.include_synonyms,
            }.items()
            if value is not None
        },
    )


def get_glossary_context(
    query: str,
    domain_ids: list[int] | None,
    glossary_ids: list[int] | None,
    include_related_terms: bool,
    include_linked_entities: bool,
    limit: int,
    db: Session,
    actor: Principal,
) -> GlossaryContextResponse:
    _validate_discovery_bounds(
        query,
        limit,
        {"domain_ids": domain_ids, "glossary_ids": glossary_ids},
    )
    results = search_service.search_marketplace(
        db,
        actor,
        query,
        entity_type="business_term",
        domain_ids=domain_ids,
        glossary_ids=glossary_ids,
        include_synonyms=True,
        limit=limit,
    )
    matches = []
    for entry, synonyms in _term_page(results.results, db, actor):
        term, glossary, domain = entry.term, entry.glossary, entry.domain
        related_terms: list[EntityReference] = []
        linked_products: list[EntityReference] = []
        linked_use_cases: list[EntityReference] = []
        if include_related_terms:
            relations = term_relationship_service.list_relationships(
                db,
                term.id,
                "both",
                actor,
                False,
                0,
                settings.max_returned_relationships,
            )
            for relation in relations:
                related_id = (
                    relation.object_term_id
                    if relation.subject_term_id == term.id
                    else relation.subject_term_id
                )
                related = business_term_service.readable_term(db, related_id, actor)
                related_terms.append(
                    _reference(
                        "business_term",
                        related.id,
                        related.name,
                        related.definition,
                        db,
                    )
                )
        if include_linked_entities:
            product_ids = db.scalars(
                select(DataProductBusinessTerm.data_product_id)
                .where(
                    DataProductBusinessTerm.business_term_id == term.id,
                    DataProductBusinessTerm.state == "published",
                )
                .order_by(DataProductBusinessTerm.data_product_id)
                .limit(settings.max_traversed_entities)
            )
            for product_id in product_ids:
                if any(
                    link.business_term_id == term.id
                    for link in data_product_service.list_business_term_links(
                        product_id, db, actor, limit=settings.max_traversed_entities
                    )
                ):
                    product = data_product_service.get_data_product_or_404(
                        product_id, db
                    )
                    linked_products.append(
                        _reference(
                            "data_product",
                            product.id,
                            product.name,
                            product.definition,
                            db,
                            product.domain_id,
                        )
                    )
            use_case_ids = db.scalars(
                select(UseCaseBusinessTerm.use_case_id)
                .where(UseCaseBusinessTerm.business_term_id == term.id)
                .order_by(UseCaseBusinessTerm.use_case_id)
                .limit(settings.max_traversed_entities)
            )
            for use_case_id in use_case_ids:
                use_case = use_case_service.read_use_case(use_case_id, db, actor)
                detail = use_case_service.use_case_detail(use_case, db, actor)
                if any(related.id == term.id for related in detail.business_terms):
                    linked_use_cases.append(
                        _reference(
                            "use_case",
                            use_case.id,
                            use_case.name,
                            use_case.description,
                            db,
                            use_case.domain_id,
                        )
                    )
        matches.append(
            GlossaryTermContext(
                term=_reference(
                    "business_term",
                    term.id,
                    term.name,
                    term.definition,
                    db,
                    glossary.domain_id,
                ),
                definition=term.definition,
                synonyms=synonyms,
                glossary=_reference(
                    "glossary", glossary.id, glossary.name, glossary.description, db
                ),
                domain=(
                    _reference(
                        "domain",
                        domain.id,
                        domain.name,
                        domain.description,
                        db,
                        domain.id,
                    )
                    if domain is not None
                    else None
                ),
                related_terms=related_terms,
                linked_data_products=linked_products,
                linked_use_cases=linked_use_cases,
            )
        )
    return GlossaryContextResponse(
        query=query,
        matches=matches,
        # Ambiguity describes all authorized matches, even when the requested window contains only one.
        ambiguous=results.total > 1,
        warnings=[
            "More matching business terms exist; narrow the query or increase the limit."
        ]
        if results.total > len(matches)
        else [],
    )


def _entity_metadata(
    entity_type: McpEntityType, entity_id: int, db: Session, actor: Principal
) -> RelationshipNode:
    if entity_type == "data_product":
        entity = data_product_service.get_data_product_or_404(entity_id, db)
        name, description, domain_id = entity.name, entity.definition, entity.domain_id
    elif entity_type == "use_case":
        entity = use_case_service.read_use_case(entity_id, db, actor)
        name, description, domain_id = (
            entity.name,
            entity.description,
            entity.domain_id,
        )
    elif entity_type == "business_term":
        entity = business_term_service.readable_term(db, entity_id, actor)
        name, description, domain_id = entity.name, entity.definition, None
        glossary = glossary_service.get_readable_glossary(db, entity.glossary_id, actor)
        domain_id = glossary.domain_id
    elif entity_type == "glossary":
        entity = glossary_service.get_readable_glossary(db, entity_id, actor)
        name, description, domain_id = entity.name, entity.description, entity.domain_id
    else:
        entity = asset_service.read_asset(entity_id, db)
        name, description, domain_id = (
            entity.display_name or entity.name,
            entity.description,
            None,
        )
    domain = db.get(Domain, domain_id) if domain_id is not None else None
    composite_id = f"{entity_type}:{entity_id}"
    return RelationshipNode(
        id=composite_id,
        entity_id=entity_id,
        entity_type=entity_type,
        name=name,
        description=description,
        domain_id=domain_id,
        domain_name=domain.name if domain is not None else None,
        url=marketplace_url(entity_type, entity_id),
    )


def _edge(
    current: RelationshipNode,
    neighbor: RelationshipNode,
    relationship_id: str,
    relationship_type: str,
    direction: Literal["incoming", "outgoing"],
    label: str | None = None,
) -> RelationshipEdge:
    source, target = (
        (current, neighbor) if direction == "outgoing" else (neighbor, current)
    )
    return RelationshipEdge(
        id=relationship_id,
        source_id=source.id,
        source_type=source.entity_type,
        target_id=target.id,
        target_type=target.entity_type,
        relationship_type=relationship_type,
        relationship_label=label,
        direction=direction,
    )


def _linked_products_for_use_case(
    use_case_id: int, db: Session
) -> list[EntityReference]:
    products = db.scalars(
        select(DataProduct)
        .join(
            DataProductUseCase,
            DataProductUseCase.data_product_id == DataProduct.id,
        )
        .where(DataProductUseCase.use_case_id == use_case_id)
        .order_by(DataProduct.name, DataProduct.id)
        .limit(settings.max_traversed_entities)
    )
    return [
        _reference(
            "data_product",
            product.id,
            product.name,
            product.definition,
            db,
            product.domain_id,
        )
        for product in products
    ]


def _neighbors(
    current: RelationshipNode,
    direction: TraversalDirection,
    edge_filter: set[str],
    db: Session,
    actor: Principal,
) -> tuple[list[tuple[RelationshipNode, RelationshipEdge]], bool]:
    # Source-level caps can omit edges before the final graph budget is reached.
    found: list[tuple[RelationshipNode, RelationshipEdge]] = []
    source_limited = False

    def bounded[Item](rows: Iterable[Item], limit: int) -> list[Item]:
        # Uncounted sources cannot prove completeness when their bounded window is full.
        nonlocal source_limited
        page = list(rows)
        source_limited |= len(page) >= limit
        return page

    def product_term_links(product_id: int) -> list[DataProductBusinessTermResponse]:
        # Hidden or draft term links can consume a source window before readable results are returned.
        nonlocal source_limited
        limit = settings.max_traversed_entities
        links = data_product_service.list_business_term_links(
            product_id, db, actor, limit=limit
        )
        source_limited |= (
            db.scalar(
                select(DataProductBusinessTerm.id)
                .where(DataProductBusinessTerm.data_product_id == product_id)
                .order_by(DataProductBusinessTerm.id)
                .offset(limit)
                .limit(1)
            )
            is not None
        )
        return links

    def add(
        entity_type: McpEntityType,
        entity_id: int,
        relationship_id: str,
        relationship_type: str,
        edge_direction: Literal["incoming", "outgoing"],
        label: str | None = None,
    ) -> None:
        if direction != "both" and direction != edge_direction:
            return
        if edge_filter and relationship_type not in edge_filter:
            return
        try:
            node = _entity_metadata(entity_type, entity_id, db, actor)
        except HTTPException as exc:
            if exc.status_code in (403, 404):
                return
            raise
        found.append(
            (
                node,
                _edge(
                    current,
                    node,
                    relationship_id,
                    relationship_type,
                    edge_direction,
                    label,
                ),
            )
        )

    identifier = current.entity_id
    if current.entity_type == "data_product":
        for use_case in bounded(
            data_product_service.list_use_cases(
                identifier, db, limit=settings.max_traversed_entities
            ),
            settings.max_traversed_entities,
        ):
            add(
                "use_case",
                use_case.id,
                f"data-product-use-case:{identifier}:{use_case.id}",
                "data_product_use_case",
                "outgoing",
            )
        assets = data_product_service.list_linked_assets(
            identifier,
            db,
            search="",
            asset_type_id=None,
            source_system_id=None,
            status=None,
            offset=0,
            limit=settings.max_traversed_entities,
        )
        source_limited |= assets.total > len(assets.items)
        for association in assets.items:
            add(
                "data_asset",
                association.asset.id,
                f"data-product-asset:{association.id}",
                "data_product_asset",
                "outgoing",
            )
        for link in product_term_links(identifier):
            add(
                "business_term",
                link.business_term_id,
                f"data-product-term:{link.id}",
                "data_product_business_term",
                "outgoing",
            )
    elif current.entity_type == "use_case":
        use_case = use_case_service.read_use_case(identifier, db, actor)
        detail = use_case_service.use_case_detail(use_case, db, actor)
        for term in detail.business_terms:
            add(
                "business_term",
                term.id,
                f"use-case-term:{identifier}:{term.id}",
                "use_case_business_term",
                "outgoing",
            )
        products = db.scalars(
            select(DataProductUseCase.data_product_id)
            .where(DataProductUseCase.use_case_id == identifier)
            .order_by(DataProductUseCase.data_product_id)
            .limit(settings.max_traversed_entities)
        )
        for product_id in bounded(products, settings.max_traversed_entities):
            add(
                "data_product",
                product_id,
                f"data-product-use-case:{product_id}:{identifier}",
                "data_product_use_case",
                "incoming",
            )
    elif current.entity_type == "business_term":
        term_relations = term_relationship_service.list_relationships(
            db,
            identifier,
            direction,
            actor,
            False,
            0,
            settings.max_returned_relationships,
        )
        for relation in bounded(term_relations, settings.max_returned_relationships):
            relation_direction = relation.direction
            other_id = (
                relation.object_term_id
                if relation.subject_term_id == identifier
                else relation.subject_term_id
            )
            add(
                "business_term",
                other_id,
                f"business-term-relationship:{relation.id}",
                relation.type_key,
                relation_direction,
                relation.type_label,
            )
        links = db.scalars(
            select(DataProductBusinessTerm)
            .where(
                DataProductBusinessTerm.business_term_id == identifier,
                DataProductBusinessTerm.state == "published",
            )
            .order_by(DataProductBusinessTerm.id)
            .limit(settings.max_traversed_entities)
        )
        for link in bounded(links, settings.max_traversed_entities):
            if any(
                visible.business_term_id == identifier
                for visible in product_term_links(link.data_product_id)
            ):
                add(
                    "data_product",
                    link.data_product_id,
                    f"data-product-term:{link.id}",
                    "data_product_business_term",
                    "incoming",
                )
        use_case_ids = db.scalars(
            select(UseCaseBusinessTerm.use_case_id)
            .where(UseCaseBusinessTerm.business_term_id == identifier)
            .order_by(UseCaseBusinessTerm.use_case_id)
            .limit(settings.max_traversed_entities)
        )
        for use_case_id in bounded(use_case_ids, settings.max_traversed_entities):
            add(
                "use_case",
                use_case_id,
                f"use-case-term:{use_case_id}:{identifier}",
                "use_case_business_term",
                "incoming",
            )
        term = business_term_service.readable_term(db, identifier, actor)
        add(
            "glossary",
            term.glossary_id,
            f"glossary-term:{term.glossary_id}:{identifier}",
            "glossary_business_term",
            "incoming",
        )
    elif current.entity_type == "glossary":
        glossary = glossary_service.get_readable_glossary(db, identifier, actor)
        if glossary.glossary_parent_id is not None:
            add(
                "glossary",
                glossary.glossary_parent_id,
                f"glossary-parent:{glossary.glossary_parent_id}:{identifier}",
                "glossary_hierarchy",
                "incoming",
            )
        for child in bounded(
            glossary_service.list_glossary_children(
                identifier, db, actor, 0, settings.max_traversed_entities
            ),
            settings.max_traversed_entities,
        ):
            add(
                "glossary",
                child.id,
                f"glossary-parent:{identifier}:{child.id}",
                "glossary_hierarchy",
                "outgoing",
            )
        terms = glossary_service.list_glossary_terms(
            identifier,
            db,
            actor,
            offset=0,
            limit=min(settings.max_traversed_entities, 200),
        )
        source_limited |= terms.total > len(terms.items)
        for term in terms.items:
            add(
                "business_term",
                term.id,
                f"glossary-term:{identifier}:{term.id}",
                "glossary_business_term",
                "outgoing",
            )
    else:
        relations = asset_relationship_service.list_asset_relationships(
            identifier,
            db,
            direction=direction,
            relationship_type_ids=None,
            offset=0,
            limit=settings.max_returned_relationships,
        )
        source_limited |= relations.total > len(relations.items)
        for relation in relations.items:
            outgoing = relation.source_asset_id == identifier
            add(
                "data_asset",
                relation.target_asset_id if outgoing else relation.source_asset_id,
                f"asset-relationship:{relation.id}",
                relation.relationship_type.code,
                "outgoing" if outgoing else "incoming",
                relation.relationship_type.name,
            )
        association = db.scalar(
            select(DataProductAsset).where(DataProductAsset.asset_id == identifier)
        )
        if association is not None:
            add(
                "data_product",
                association.data_product_id,
                f"data-product-asset:{association.id}",
                "data_product_asset",
                "incoming",
            )
    return found, source_limited


def get_related_entities(
    entity_type: McpEntityType,
    entity_id: int,
    target_entity_types: list[McpEntityType] | None,
    relationship_types: list[str] | None,
    direction: TraversalDirection,
    max_depth: int,
    max_entities: int,
    max_relationships: int,
    db: Session,
    actor: Principal,
) -> RelatedEntitiesResponse:
    if (
        not 1 <= max_depth <= settings.max_relationship_depth
        or not 1 <= max_entities <= settings.max_traversed_entities
        or not 1 <= max_relationships <= settings.max_returned_relationships
    ):
        raise HTTPException(status_code=422, detail="Invalid relationship limits")
    if relationship_types and len(relationship_types) > settings.max_filter_list_length:
        raise HTTPException(status_code=422, detail="Too many relationship filters")
    if (
        target_entity_types
        and len(target_entity_types) > settings.max_filter_list_length
    ):
        raise HTTPException(status_code=422, detail="Too many entity type filters")
    if relationship_types:
        requested_relationship_types = set(relationship_types)
        supported_relationship_types = requested_relationship_types.intersection(
            {
                "data_product_use_case",
                "data_product_asset",
                "data_product_business_term",
                "use_case_business_term",
                "glossary_business_term",
                "glossary_hierarchy",
            }
        )
        supported_relationship_types.update(
            db.scalars(
                select(AssetRelationshipType.code).where(
                    AssetRelationshipType.code.in_(requested_relationship_types)
                )
            )
        )
        term_relationships = restrict_to_visible(
            select(RelationshipType.key)
            .join(Glossary, Glossary.id == RelationshipType.glossary_id)
            .where(RelationshipType.key.in_(requested_relationship_types)),
            actor,
        )
        supported_relationship_types.update(db.scalars(term_relationships))
        if requested_relationship_types - supported_relationship_types:
            raise HTTPException(
                status_code=422, detail="Unknown relationship type filter"
            )
    root = _entity_metadata(entity_type, entity_id, db, actor)
    target_types = set(target_entity_types or [])
    edge_filter = set(relationship_types or [])
    nodes: dict[str, RelationshipNode] = {root.id: root}
    edges: dict[str, RelationshipEdge] = {}
    depths = {root.id: 0}
    frontier = deque([root])
    truncated = False
    source_limited = False

    while frontier:
        current = frontier.popleft()
        depth = depths[current.id]
        if depth >= max_depth:
            continue
        neighbors, limited = _neighbors(current, direction, edge_filter, db, actor)
        source_limited |= limited
        for node, edge in neighbors:
            if target_types and node.entity_type not in target_types:
                continue
            if edge.id not in edges and len(edges) >= max_relationships:
                truncated = True
                break
            if node.id not in nodes and len(nodes) >= max_entities:
                truncated = True
                break
            edges[edge.id] = edge
            if node.id not in nodes:
                nodes[node.id] = node
                depths[node.id] = depth + 1
                frontier.append(node)
        if truncated:
            break
    depth_reached = max(depths.values(), default=0)
    return RelatedEntitiesResponse(
        scope_limited=isinstance(actor, AgentPrincipal),
        scope_domain_id=actor.domain_id if isinstance(actor, AgentPrincipal) else None,
        root=root,
        nodes=[node for node_id, node in nodes.items() if node_id != root.id],
        edges=list(edges.values()),
        depth_reached=depth_reached,
        truncated=truncated or source_limited,
        warnings=[
            "Relationship discovery reached a source limit; additional matches may exist."
        ]
        if source_limited
        else [],
    )


def agent_tool_lookup(
    authorization: str | None,
    tool_name: str,
    *,
    registered: bool,
    correlation_id: str,
) -> bool:
    # Resolve current agent authority before input validation can reveal a hidden tool's schema.
    if authorization is None:
        return registered
    with SessionLocal() as db:
        actor = resolve_principal(db, None, authorization)
        assert isinstance(actor, AgentPrincipal)
        if registered and tool_name in _agent_catalogue_grants(db, actor):
            return True
        # Both lookup failures require a receipt, so an audit outage cannot become a registration oracle.
        # Unknown names use a fixed label; attacker-supplied names and arguments never enter receipts.
        denial = HTTPException(403 if registered else 404, "Tool not available")
        try:
            with invocation_log(
                actor,
                tool_name if registered else "unknown",
                correlation_id=correlation_id,
                business_session=db,
            ):
                raise denial
        except HTTPException as error:
            if error is not denial:
                raise
        return False


def agent_tool_grants(authorization: str | None) -> frozenset[str] | None:
    """Return the tools an agent credential may use, or None when no agent credential is presented."""
    # Human sessions and anonymous discovery keep the full catalogue; every call is still authorized.
    if authorization is None:
        return None
    # An inactive or unknown credential raises 401 so a client learns at connect time, not mid-conversation.
    with SessionLocal() as db:
        actor = resolve_principal(db, None, authorization)
        assert isinstance(actor, AgentPrincipal)
        return _agent_catalogue_grants(db, actor)


def _agent_catalogue_grants(db: Session, actor: AgentPrincipal) -> frozenset[str]:
    # Lookup and discovery share the existing contribution-aware catalogue boundary.
    grants = granted_tool_names(actor)
    issue_tools = {"data_issue_create", "data_issue_add_comment"}
    # A domain setting narrows advertised tools without modifying the saved agent grants.
    if (
        grants & issue_tools
        and not availability(
            db, actor, ContributionSubject.DATA_ISSUE, actor.domain_id
        ).allowed
    ):
        return grants - issue_tools
    return grants


def authorize_maturity_enterprise(actor: Principal) -> None:
    """Keep MCP's enterprise evidence grant additional to the caller's own capability."""
    maturity_service.authorize_evaluation(actor)
    if (
        isinstance(actor, AgentPrincipal)
        and "data_management_maturity:enterprise_read" not in actor.permissions
    ):
        raise HTTPException(
            403,
            "An explicit enterprise Data Management Maturity grant is required",
        )


def create_use_case(
    data: UseCaseWrite, db: Session, actor: Principal, *, request_id: UUID | None = None
) -> CreateUseCaseResponse:
    # Reuse catalogue creation so permissions, term visibility, audit and indexing stay consistent.
    use_case = (
        use_case_service.create_use_case(data, db, actor)
        if request_id is None
        else mutations.create_use_case(data, db, actor, request_id)
    )
    return CreateUseCaseResponse(
        **UseCaseResponse.model_validate(use_case).model_dump(),
        url=marketplace_url("use_case", use_case.id),
    )


@dataclass(frozen=True)
class ReadAuthentication:
    # Independent discovery carries identifiers/grants and initiating attribution, never ORM state.
    principal: int | AgentPrincipal
    caller: CallerSnapshot


def authenticate_independent_read(
    cookie: str | None,
    authorization: str | None,
    *,
    tool_name: Literal["data_management_search"],
    correlation_id: str,
) -> ReadAuthentication:
    # Finish authentication and explicit grants before independent retrieval can borrow the pool.
    if authorization is None and (not cookie or read_session_token(cookie) is None):
        raise HTTPException(401, "Not authenticated")
    caller = None
    try:
        with SessionLocal() as db:
            actor = resolve_principal(db, cookie, authorization)
            caller = snapshot(actor)
            if isinstance(actor, AgentPrincipal):
                require_tool(actor, tool_name, None)
            return ReadAuthentication(
                actor if isinstance(actor, AgentPrincipal) else actor.id, caller
            )
    except BaseException:
        # Invalid credentials have no verified caller; checked grant denials retain their required receipt.
        if caller is not None:
            with invocation_log(caller, tool_name, correlation_id=correlation_id):
                raise
        raise


def run_authenticated[ResultT](
    cookie: str | None,
    operation: Callable[[Session, Principal], ResultT],
    authorization: str | None = None,
    *,
    tool_name: str | None = None,
    action: str | None = None,
    correlation_id: str | None = None,
    maturity_snapshot: bool = False,
) -> ResultT:
    """Resolve either caller kind, enforce agent grants and persist content-free invocation receipts."""
    # Anonymous requests are rejected before allocating a database session.
    if authorization is None and (not cookie or read_session_token(cookie) is None):
        raise HTTPException(401, "Not authenticated")
    with SessionLocal() as db:
        # Maturity authentication and measurements must share the same consistent catalogue snapshot.
        if maturity_snapshot:
            maturity_service.establish_snapshot(db)
        actor = resolve_principal(db, cookie, authorization)
        with invocation_log(
            actor,
            tool_name or "unknown",
            action,
            correlation_id,
            business_session=db,
        ):
            if isinstance(actor, AgentPrincipal):
                require_tool(actor, tool_name, action)
            with (
                scoped_agent_session(db, actor)
                if isinstance(actor, AgentPrincipal)
                and tool_name
                not in (
                    *API_POLICY_TOOLS,
                    *GLOBAL_READ_TOOLS,
                    *CALLER_READ_TOOLS,
                    # History selects either exact-domain Check ownership or legacy Asset scope.
                    "data_quality_get_check_history",
                    "data_product_publish",
                    "data_product_validate_publication",
                    "data_product_create_publication_draft",
                )
                else nullcontext()
            ):
                return operation(db, actor)


def _asset_product_summary(product: DataProduct, owner: User) -> AssetSearchDataProduct:
    # The bounded projection omits whole definitions explicitly; it never clips canonical text.
    return AssetSearchDataProduct(
        id=product.id,
        name=product.name,
        definition=None,
        definition_included=False,
        owner=OwnerSummary(user_id=owner.id, display_name=_display_name(owner)),
    )


def asset_metadata(
    asset: Asset,
    db: Session,
    *,
    product_relationships: AssetProductExpansion,
    product_page: data_product_service.AssetProductPage,
    authorization_filtered: bool = False,
) -> AssetSearchItem:
    # Both Asset discovery and direct reads expose the same curated ownership and technical metadata.
    products = [
        _asset_product_summary(product, owner) for product, owner in product_page.items
    ]
    first = (
        _asset_product_summary(*product_page.first)
        if product_page.first is not None
        else None
    )
    metadata = _relationship_metadata(
        included=product_relationships.included,
        returned=len(products),
        total=product_page.total,
        offset=product_relationships.offset,
        limit=product_relationships.limit,
        filtered=authorization_filtered,
    )
    return AssetSearchItem(
        id=asset.id,
        name=asset.name,
        display_name=asset.display_name,
        definition=asset.description,
        external_qualified_name=asset.external_qualified_name,
        asset_type=AssetTypeSummary.model_validate(asset.asset_type),
        status=asset.status,
        source_system=SourceSystemSummary.model_validate(asset.source_system)
        if asset.source_system
        else None,
        data_product=first,
        data_products=products,
        data_products_meta=metadata,
        data_owner_id=asset.data_owner_id,
        ownership=resolve_ownership(asset, db),
        lineage_levels=["table", "column"]
        if asset.asset_type.code == "table"
        else ["column"]
        if asset.asset_type.code == "column"
        else [],
        created_at=asset.created_at,
        updated_at=asset.updated_at,
        url=marketplace_url("data_asset", asset.id),
    )


def get_asset(
    asset_id: int,
    db: Session,
    *,
    product_relationships: AssetProductExpansion | None = None,
) -> AssetSearchItem:
    # This explicitly global read returns no raw connector payloads or source credentials.
    asset = asset_service.read_asset(asset_id, db)
    product_relationships = product_relationships or AssetProductExpansion()
    page = data_product_service.read_asset_product_pages(
        [asset.id],
        db,
        included=product_relationships.included,
        offset=product_relationships.offset,
        limit=product_relationships.limit,
    )[asset.id]
    return asset_metadata(
        asset, db, product_relationships=product_relationships, product_page=page
    )


def get_source_system(source_system_id: int, db: Session) -> SourceSystemSearchItem:
    # Counts and Application ownership describe the source; connection configuration is intentionally absent.
    system = db.get(SourceSystem, source_system_id)
    if system is None:
        raise HTTPException(404, "Source system not found")
    owner = (
        db.get(User, system.application_owner_id)
        if system.application_owner_id
        else None
    )
    count = (
        db.scalar(
            select(func.count())
            .select_from(Asset)
            .where(Asset.source_system_id == system.id)
        )
        or 0
    )
    return SourceSystemSearchItem(
        id=system.id,
        code=system.code,
        name=system.name,
        source_type=system.source_type,
        description=system.description,
        environment=system.environment,
        is_active=system.is_active,
        application_owner=OwnerSummary(
            user_id=owner.id,
            display_name=_display_name(owner),
            ownership_type="application_owner",
        )
        if owner
        else None,
        asset_count=count,
        created_at=system.created_at,
        updated_at=system.updated_at,
        url=marketplace_url("source_system", system.id),
    )


def get_business_term(
    business_term_id: int,
    db: Session,
    actor: Principal,
    *,
    include_mapped_assets: bool = False,
    mapped_assets_offset: int = 0,
    mapped_assets_limit: int = 25,
) -> BusinessTermDetail:
    # Read canonical definition metadata in any glossary without granting revision editing or publication rights.
    term = db.get(BusinessTerm, business_term_id)
    if term is None:
        raise HTTPException(404, "Business term not found")
    glossary = db.get(Glossary, term.glossary_id)
    # Personal credentials cannot bypass private-glossary access through a global detail tool.
    if (
        glossary is not None
        and not isinstance(actor, AgentPrincipal)
        and not glossary_service.can_read(db, glossary, actor)
    ):
        raise HTTPException(404, "Business term not found")
    business_term_service.require_readable_source(db, term, actor)
    owner = db.get(User, term.business_term_owner_id)
    if glossary is None or owner is None:
        raise HTTPException(409, "Business term ownership changed")
    reference = _reference(
        "business_term", term.id, term.name, term.definition, db, glossary.domain_id
    )
    authoritative = term.effective_concept
    revision_id = (
        authoritative.published_revision_id or authoritative.working_revision_id
    )
    revision = db.get(BusinessTermRevision, revision_id) if revision_id else None
    definition = revision.definition if revision else term.definition
    # Mapping expansion has its own checked Term and Asset-read boundaries, independent of a global detail grant.
    mappings = (
        asset_mapping_service.list_mapping_page(
            db, actor, term.id, offset=mapped_assets_offset, limit=mapped_assets_limit
        )
        if include_mapped_assets
        else None
    )
    return BusinessTermDetail(
        **reference.model_dump(exclude={"name", "description"}),
        name=revision.name if revision else term.name,
        description=definition,
        definition=definition,
        glossary_id=glossary.id,
        glossary_name=glossary.name,
        status=("published" if authoritative.published_revision_id else "draft")
        if revision
        else term.status,
        archived=term.archived,
        version=revision.revision_number if revision else term.version,
        synonyms=_term_synonyms([term], db).get(term.id, []),
        owner=OwnerSummary(user_id=owner.id, display_name=_display_name(owner)),
        created_at=term.created_at,
        updated_at=term.updated_at,
        mapped_assets=mappings.items if mappings else [],
        mapped_assets_meta=_relationship_metadata(
            included=include_mapped_assets,
            returned=len(mappings.items) if mappings else 0,
            total=mappings.total if mappings else None,
            offset=mapped_assets_offset,
            limit=mapped_assets_limit,
            filtered=False,
        ),
        mapping_basis="explicit_business_term_asset_mapping" if mappings else None,
        mapped_assets_with_active_checks=mappings.with_active_checks
        if mappings
        else None,
    )


def _business_values_for_use_case(
    use_case_id: int, db: Session
) -> tuple[list[BusinessValueResponse], bool]:
    # Entry points authorize the parent first; its join also applies existing agent domain filters.
    limit = settings.max_returned_relationships
    values = list(
        db.scalars(
            select(BusinessValue)
            .join(UseCase, BusinessValue.use_case_id == UseCase.id)
            .where(UseCase.id == use_case_id)
            .order_by(BusinessValue.id)
            .limit(limit + 1)
        )
    )
    return (
        [BusinessValueResponse.model_validate(value) for value in values[:limit]],
        len(values) > limit,
    )


def get_use_case(use_case_id: int, db: Session) -> UseCaseDetail:
    # The read-only metadata grant spans domains but does not create contracts or alter this Use Case.
    use_case = db.get(UseCase, use_case_id)
    if use_case is None:
        raise HTTPException(404, "Use case not found")
    owner = db.get(User, use_case.use_case_owner_id)
    if owner is None:
        raise HTTPException(409, "Use case ownership changed")
    reference = _reference(
        "use_case",
        use_case.id,
        use_case.name,
        use_case.description,
        db,
        use_case.domain_id,
    )
    business_values, truncated = _business_values_for_use_case(use_case.id, db)
    return UseCaseDetail(
        **reference.model_dump(),
        **StrategicAssessmentResponse.model_validate(use_case).model_dump(),
        business_objective=use_case.business_objective,
        type=use_case.type,
        status=use_case.status,
        business_values=business_values,
        business_values_truncated=truncated,
        owner=OwnerSummary(user_id=owner.id, display_name=_display_name(owner)),
        created_at=use_case.created_at,
        updated_at=use_case.updated_at,
    )


def search_critical_data_elements(
    data: SearchCriticalDataElementsInput, db: Session, actor: Principal
) -> SearchCriticalDataElementsResponse:
    # Shared discovery applies Term privacy, designation domain, filters and pagination before returning summaries.
    _validate_discovery_bounds(
        data.query,
        data.limit,
        {
            "domain_ids": data.domain_ids,
            "owner_ids": data.owner_ids,
            "statuses": data.statuses,
        },
    )
    result = search_service.search_marketplace(
        db,
        actor,
        data.query,
        entity_type="critical_data_element",
        domain_ids=data.domain_ids,
        owner_ids=data.owner_ids,
        statuses=data.statuses,
        offset=data.offset,
        limit=data.limit,
    )
    items = []
    # Resolve stable identities from the same visible rows, never by potentially duplicated Term names.
    term_statement = restrict_to_visible(
        select(CriticalDataElement.id, CriticalDataElement.business_term_id)
        .join(BusinessTerm, BusinessTerm.id == CriticalDataElement.business_term_id)
        .join(Glossary, Glossary.id == BusinessTerm.glossary_id)
        .where(CriticalDataElement.id.in_([item.id for item in result.results])),
        actor,
    )
    if isinstance(actor, AgentPrincipal):
        term_statement = term_statement.where(
            CriticalDataElement.data_domain_id == actor.domain_id
        )
    term_ids = dict(db.execute(term_statement).all()) if result.results else {}
    for item in result.results:
        if item.id not in term_ids:
            raise HTTPException(409, "Catalogue visibility changed; retry the search")
        # These non-null values are guaranteed by the CDE projection and its required database fields.
        assert item.entity_subtype is not None and item.status is not None
        items.append(
            CriticalDataElementSearchItem(
                id=item.id,
                business_term_name=item.title,
                business_term_id=term_ids[item.id],
                scope="ENTERPRISE" if item.domain_id is None else "DOMAIN",
                domain_id=item.domain_id,
                domain_name=item.domain_name,
                criticality=Criticality(item.entity_subtype),
                status=CDEStatus(item.status),
                justification=item.description or "",
                owner=OwnerSummary(
                    user_id=item.owner_id, display_name=item.owner_name or ""
                )
                if item.owner_id is not None
                else None,
                updated_at=item.updated_at,
                url=marketplace_url("critical_data_element", item.id),
            )
        )
    return SearchCriticalDataElementsResponse(
        query=result.query,
        items=items,
        pagination=_pagination(result, data.offset, data.limit),
        filters_applied=data.model_dump(
            exclude={"query", "offset", "limit"}, exclude_none=True
        ),
    )


def catalog_relationship_grants(
    cookie: str | None,
    authorization: str | None,
    names: set[str],
    analytical_names: set[str],
) -> frozenset[str]:
    """Limit generated relationship hints using live authority without changing tool registration."""
    if cookie is None and authorization is None:
        return frozenset()
    with SessionLocal() as db:
        try:
            actor = resolve_principal(db, cookie, authorization)
            permitted = set(names)
            if isinstance(actor, AgentPrincipal):
                permitted.intersection_update(granted_tool_names(actor))
            elif actor.is_disabled:
                return frozenset()
            try:
                authorize_maturity_enterprise(actor)
            except HTTPException:
                permitted.difference_update(analytical_names)
            return frozenset(permitted)
        except HTTPException:
            return frozenset()
