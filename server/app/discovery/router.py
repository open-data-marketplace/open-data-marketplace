"""Explicit public-safe read API; existing authenticated endpoints and permissions remain intact."""

from datetime import date
from typing import Annotated, Literal

from fastapi import APIRouter, Depends, HTTPException, Query, Request, Response
from sqlalchemy import ColumnElement, false, func, or_, select

from app.application_domains.custodian_service import read_custodians
from app.application_domains.model import ApplicationDomain
from app.application_domains.schemas import (
    ApplicationDomainCustodians,
    ApplicationDomainResponse,
    ApplicationDomainSourceSystemPage,
    ExplorerSourceSystem,
    ExplorerSourceSystemPage,
    PublicApplicationDomainResponse,
)
from app.application_domains.service import (
    list_domain_source_systems,
    list_explorer_sources,
)
from app.assets import attribute_service, document_service, lineage_service
from app.assets.hierarchy import read_hierarchy
from app.assets.lineage_schemas import LineageGraphResponse
from app.assets.model import (
    Asset,
    AssetRelationship,
    AssetRelationshipType,
    AssetStatus,
    AssetType,
)
from app.assets.ownership_service import resolve_ownership
from app.assets.relationship_service import relationship_inventory_filters
from app.assets.schemas import (
    AssetAttributes,
    AssetDataProductSummary,
    AssetDetailRead,
    AssetOwnerAssignment,
    AssetPageResponse,
    AssetRelationshipPageResponse,
    AssetRelationshipRead,
    AssetRelationshipTypeRead,
    AssetSummary,
    AssetTypeListItem,
    AssetTypePageResponse,
    AssetTypeRead,
    AssetTypeSummary,
)
from app.authorization.contribution_catalogue import ContributionGroup
from app.authorization.experience_access import request_allows_experience
from app.business_terms.asset_mapping_service import (
    AssetBusinessTermSummary,
    LinkedTermAssetPage,
    list_asset_business_term_summaries,
    list_linked_term_assets,
)
from app.business_terms.detail_service import enrich_detail
from app.business_terms.explorer import (
    ExplorerGraph,
    LineageView,
    read_asset_explorer,
    read_explorer,
    read_logical_explorer,
    read_product_explorer,
    read_use_case_explorer,
)
from app.business_terms.models.revision import BusinessTermRevision as Revision
from app.business_terms.models.revision import BusinessTermRevisionProperty
from app.business_terms.models.term import BusinessTerm
from app.business_terms.schemas import (
    BusinessTermKind,
    BusinessTermPage,
    BusinessTermResponse,
    TermProperty,
)
from app.business_values.model import BusinessValue
from app.business_values.schemas import BusinessValueResponse
from app.classifications.discovery import (
    ClassificationDiscoveryCounts,
    ClassificationDiscoveryFacets,
    ClassificationDiscoveryPage,
    ClassifiedResultItem,
)
from app.classifications.model import Classification, ClassificationAssignment
from app.classifications.schemas import (
    BatchRequest,
    ClassificationDiscoveryFilters,
    ClassificationResponse,
    ClassificationStatistic,
    EffectiveClassification,
)
from app.core.dependencies import CatalogueReader, DatabaseSession
from app.critical_data_elements.model import CriticalDataElement as CDE
from app.critical_data_elements.repository import related_asset_pairs
from app.critical_data_elements.schemas import (
    CatalogueSummary,
    CDEFilters,
    CDEOptions,
    CDEPage,
    CDEPermissions,
    CDEResponse,
    CDEStatistics,
)
from app.data_products.detail_schemas import ProductMajorSummary
from app.data_products.detail_service import major_summary
from app.data_products.discovery import (
    DataProductQualityStatus,
    DataProductSort,
    discover_data_products,
)
from app.data_products.membership import REMOVAL_FORBIDDEN_REASON
from app.data_products.model import (
    DataProduct,
    DataProductAsset,
    DataProductBusinessTerm,
)
from app.data_products.schemas import (
    DataProductAssetPageResponse,
    DataProductAssetResponse,
    DataProductBusinessTermResponse,
    DataProductDiscoveryPage,
    DataProductResponse,
)
from app.data_products.status import DataProductStatus
from app.data_quality.router import asset_router as asset_quality_router
from app.data_quality.router import read_router as quality_read_router
from app.discovery.catalogue import PublicCatalogue
from app.discovery.classifications import public_effective_classifications
from app.discovery.visibility import MODELS
from app.domains.model import Domain
from app.domains.schemas import DomainResponse, DomainStewardsResponse
from app.domains.service import list_domain_stewards
from app.glossaries.model import Glossary
from app.glossaries.schemas import (
    GlossaryAncestorsResponse,
    GlossaryResponse,
    GlossaryTermPageResponse,
)
from app.logical_data_models import browse_service as logical_browse
from app.logical_data_models.schemas import (
    LogicalEntityBrowsePage,
    LogicalIdentifierFilter,
    LogicalModelAttributeBrowsePage,
)
from app.relationships.graph import service as graph_service
from app.relationships.graph.schemas import GlossaryGraphResponse, TermGraphResponse
from app.relationships.models.relationship import (
    BusinessTermRelationship as TermRelationship,
)
from app.relationships.models.relationship_type import (
    RelationshipType as TermRelationshipType,
)
from app.relationships.schemas import (
    RelationshipPageResponse,
    RelationshipResponse,
    RelationshipTypeResponse,
)
from app.search.schemas import (
    SearchEntityType,
    SearchFilterOption,
    SearchResponse,
    SearchResultItem,
    SearchStatusOption,
)
from app.source_systems import browser_service as source_browser
from app.source_systems import public_service as public_sources
from app.source_systems import service as source_service
from app.source_systems.browser_schemas import (
    SourceAssetPage,
    SourceContainerRead,
    TechnicalAssetCode,
)
from app.source_systems.model import SourceSystem, SourceSystemSyncStatus
from app.source_systems.overview_service import read_overview
from app.source_systems.schemas import (
    PublicSourceScanPageResponse,
    PublicSourceSystemDetailRead,
    PublicSourceSystemPageResponse,
    SourceRelationshipCountRead,
    SourceSystemCatalogueRead,
    SourceSystemFilterOptions,
    SourceSystemOverviewRead,
    SourceSystemSortKey,
    SourceSystemSummary,
    SourceTypeOption,
)
from app.tags import repository as tag_repository
from app.tags.entity_types import TagEntityType
from app.tags.filtering import TagFilters, tag_predicate
from app.tags.models import Tag, TagAssignment
from app.tags.schemas import TagOverviewPage, TagOverviewSort, TagPage, TagResponse
from app.use_cases.activities import UseCaseActivityResponse, list_activities
from app.use_cases.model import UseCase, UseCaseBusinessTerm
from app.use_cases.overview import overview
from app.use_cases.overview_schemas import OverviewFilters, UseCaseOverviewPage
from app.use_cases.schemas import (
    UseCaseBusinessTermResponse,
    UseCaseContractDataProductPage,
    UseCaseDetailResponse,
    UseCasePageResponse,
    UseCaseResponse,
)
from app.use_cases.strategic_definitions import (
    StrategicDriverCode,
    StrategicImportanceFilter,
)
from app.use_cases.strategic_schemas import StrategicDriverResponse
from app.use_cases.strategy import (
    list_strategic_drivers,
    strategy_filters,
    strategy_search,
)
from app.users.model import User
from app.users.schemas import (
    UserDetailResponse,
    UserIdentity,
    UserOwnedEntityCollection,
    UserOwnedEntityPage,
)
from app.users.service import (
    get_user_identities,
    read_user_details,
    read_user_owned_entities,
)


def catalogue(
    db: DatabaseSession, reader: CatalogueReader, response: Response
) -> PublicCatalogue:
    # Even public responses are not shared-cacheable across deployment mode or session changes.
    response.headers["Cache-Control"] = "no-store"
    return PublicCatalogue(db)


Catalogue = Annotated[PublicCatalogue, Depends(catalogue)]
Offset = Annotated[int, Query(ge=0)]
Limit = Annotated[int, Query(ge=1, le=1000)]
router = APIRouter(prefix="/public", tags=["Public discovery"])
router.include_router(quality_read_router, prefix="/data-quality")
router.include_router(asset_quality_router)


@router.get(
    "/application-domain-explorer/sources", response_model=ExplorerSourceSystemPage
)
def explorer_sources(
    c: Catalogue,
    offset: Offset = 0,
    limit: Annotated[int, Query(ge=1, le=100)] = 100,
) -> ExplorerSourceSystemPage:
    # Domain explorer leaves expose only the already-public identity and association fields.
    return list_explorer_sources(c.db, offset, limit)


@router.get("/source-systems/filter-options", response_model=SourceSystemFilterOptions)
def public_source_filters(c: Catalogue) -> SourceSystemFilterOptions:
    # Shared catalogue filters contain platform labels and domain associations, never saved credentials.
    return source_service.read_filter_options(c.db)


@router.get(
    "/source-systems/{identity}/catalogue-detail",
    response_model=PublicSourceSystemDetailRead,
)
def public_source_detail(
    identity: int, c: Catalogue, include_relationship_count: bool = True
) -> PublicSourceSystemDetailRead:
    # Source details expose read-only metadata and sanitized scan outcomes.
    return public_sources.read_detail(
        identity, c.db, include_relationship_count=include_relationship_count
    )


@router.get(
    "/source-systems/{identity}/overview", response_model=SourceSystemOverviewRead
)
def public_source_overview(
    identity: int, c: Catalogue, days: Annotated[int, Query(ge=1, le=90)] = 30
) -> SourceSystemOverviewRead:
    # Public charts summarize completed catalogue imports.
    return read_overview(identity, days, c.db, catalogue_only=True)


@router.get(
    "/source-systems/{identity}/relationship-count",
    response_model=SourceRelationshipCountRead,
)
def public_source_relationship_count(
    identity: int, c: Catalogue
) -> SourceRelationshipCountRead:
    # Overview counts do not grant access to relationship management.
    return source_service.read_relationship_count(identity, c.db)


@router.get(
    "/source-systems/{identity}/asset-containers",
    response_model=list[SourceContainerRead],
)
def public_source_containers(identity: int, c: Catalogue) -> list[SourceContainerRead]:
    # Container choices are persisted catalogue metadata, not live provider discovery.
    return source_browser.list_source_containers(identity, c.db)


@router.get("/source-systems/{identity}/assets", response_model=SourceAssetPage)
def public_source_assets(
    identity: int,
    c: Catalogue,
    asset_type_codes: Annotated[list[TechnicalAssetCode] | None, Query()] = None,
    container_id: Annotated[int | None, Query(gt=0)] = None,
    search: Annotated[str, Query(max_length=255)] = "",
    status: AssetStatus | None = None,
    offset: Annotated[int, Query(ge=0)] = 0,
    limit: Annotated[int, Query(ge=1, le=100)] = 25,
) -> SourceAssetPage:
    # The same bounded source membership and containment rules govern guest asset browsing.
    return source_browser.list_source_assets(
        identity,
        c.db,
        asset_type_codes=asset_type_codes,
        container_id=container_id,
        search=search,
        status=status,
        offset=offset,
        limit=limit,
    )


@router.get(
    "/source-systems/{identity}/sync-runs",
    response_model=PublicSourceScanPageResponse,
)
def public_source_history(
    identity: int,
    c: Catalogue,
    offset: Annotated[int, Query(ge=0)] = 0,
    limit: Annotated[int, Query(ge=1, le=100)] = 25,
    status: SourceSystemSyncStatus | None = None,
) -> PublicSourceScanPageResponse:
    # Scan history discloses outcomes and counts while withholding diagnostics and configuration snapshots.
    return public_sources.list_runs(
        identity, c.db, offset=offset, limit=limit, status=status
    )


@router.get("/source-systems/{identity}", response_model=ExplorerSourceSystem)
def source_system_summary(identity: int, c: Catalogue) -> ExplorerSourceSystem:
    # A public source detail is a catalogue identity, not access to connectors or source data.
    source = c.db.get(SourceSystem, identity)
    if source is None:
        raise HTTPException(404, "Source system not found")
    return ExplorerSourceSystem.model_validate(source)


@router.get("/domains", response_model=list[DomainResponse])
def domains(
    c: Catalogue, offset: Offset = 0, limit: Limit = 100, root_only: bool = False
):
    # Domain context is drawn only from approved catalogue records.
    statement = c.query("domain")
    if root_only:
        statement = statement.where(Domain.parent_domain_id.is_(None))
    return [
        c.domain(row) for row in c.db.scalars(statement.offset(offset).limit(limit))
    ]


@router.get("/domains/{identity}", response_model=DomainResponse)
def domain(identity: int, c: Catalogue):
    # Internal descriptions and hidden parent hierarchy are never part of this projection.
    c.require("domain", identity)
    return c.domain(c.record(Domain, "domain", identity))


@router.get("/domains/{identity}/stewards", response_model=DomainStewardsResponse)
def domain_stewards(identity: int, c: Catalogue) -> DomainStewardsResponse:
    # Only publicly discoverable domains expose their existing contacts, always read-only.
    c.require("domain", identity)
    return list_domain_stewards(identity, c.db, None)


@router.get("/data-products", response_model=list[DataProductResponse])
def products(c: Catalogue, offset: Offset = 0, limit: Limit = 100):
    # Public mode selects published Products. Classification describes governance, independent of discovery.
    return [
        c.product(row)
        for row in c.db.scalars(c.query("data_product").offset(offset).limit(limit))
    ]


@router.get("/data-products/discovery", response_model=DataProductDiscoveryPage)
def product_discovery(
    request: Request,
    c: Catalogue,
    tag_filter: TagFilters,
    search: str = "",
    sort: DataProductSort = "name-asc",
    offset: Offset = 0,
    limit: Annotated[int, Query(ge=1, le=100)] = 20,
    domain_ids: Annotated[list[int] | None, Query(max_length=100)] = None,
    statuses: Annotated[list[DataProductStatus] | None, Query(max_length=6)] = None,
    types: Annotated[list[str] | None, Query(max_length=3)] = None,
    certifications: Annotated[list[bool] | None, Query(max_length=2)] = None,
    quality_statuses: Annotated[
        list[DataProductQualityStatus] | None, Query(max_length=4)
    ] = None,
    publication_methods: Annotated[
        list[Literal["steward_ui", "programmatic"]] | None, Query(max_length=2)
    ] = None,
    classifications: Annotated[
        list[
            Literal[
                "UNCLASSIFIED",
                "PUBLIC",
                "INTERNAL",
                "CONFIDENTIAL",
                "HIGHLY_CONFIDENTIAL",
            ]
        ]
        | None,
        Query(max_length=5),
    ] = None,
    version_scope: Literal["all", "latest_published"] = "all",
    grouped: bool = False,
):
    # The existing discovery engine applies one approval predicate to rows and every facet.
    for identity in tag_filter.ids:
        c.require("tag", identity)
    return discover_data_products(
        c.db,
        search=search,
        sort=sort,
        offset=offset,
        limit=limit,
        domain_ids=domain_ids,
        statuses=statuses,
        types=types,
        certifications=certifications,
        visibility=c.visibility.clause("data_product"),
        tag_filter=tag_filter,
        quality_statuses=quality_statuses,
        include_quality=request_allows_experience(
            request, ContributionGroup.QUALITY_REMEDIATION
        ),
        publication_methods=publication_methods,
        classifications=classifications,
        version_scope=version_scope,
        grouped=grouped,
    )


@router.get("/data-products/{identity}", response_model=DataProductResponse)
def product(identity: int, c: Catalogue):
    # Anonymous reads never call authenticated view-activity commits.
    c.require("data_product", identity)
    return c.product(c.db.get(MODELS["data_product"], identity))


@router.get(
    "/data-products/{identity}/assets", response_model=DataProductAssetPageResponse
)
def product_assets(identity: int, c: Catalogue, offset: Offset = 0, limit: Limit = 25):
    # A public Product is not a grant to its restricted linked Assets.
    c.require("data_product", identity)
    query = (
        select(DataProductAsset, Asset, AssetType.name)
        .join(Asset, Asset.id == DataProductAsset.asset_id)
        .join(AssetType, AssetType.id == Asset.asset_type_id)
        .where(
            DataProductAsset.data_product_id == identity,
            c.visibility.clause("data_asset"),
        )
    )
    page = c.db.execute(query.offset(offset).limit(limit)).all()
    product = c.db.get(DataProduct, identity)
    assert product is not None
    # Public sharing badges disclose only independently published siblings, never private draft identities.
    shared: dict[int, list[ProductMajorSummary]] = {}
    for asset_id, sibling in c.db.execute(
        select(DataProductAsset.asset_id, DataProduct)
        .select_from(DataProductAsset)
        .join(DataProduct, DataProduct.id == DataProductAsset.data_product_id)
        .where(
            DataProductAsset.asset_id.in_([asset.id for _link, asset, _name in page]),
            DataProduct.id != identity,
            DataProduct.family_id == product.family_id,
            c.visibility.clause("data_product"),
        )
        .order_by(DataProduct.major_version)
    ):
        shared.setdefault(asset_id, []).append(major_summary(sibling, identity, None))
    return DataProductAssetPageResponse(
        # Public Product reads expose published interfaces without granting mutation authority.
        removal_allowed=False,
        removal_blocked_reason=REMOVAL_FORBIDDEN_REASON,
        publication_required=True,
        total=c.count(query),
        items=[
            DataProductAssetResponse(
                id=link.id,
                asset=c.asset(asset),
                asset_type_name=name,
                source_system_name="Sign in for source details"
                if asset.origin != "manual"
                else None,
                sibling_data_products=shared.get(asset.id, []),
            )
            for link, asset, name in page
        ],
    )


@router.get("/glossaries", response_model=list[GlossaryResponse])
def glossaries(
    c: Catalogue,
    offset: Offset = 0,
    limit: Limit = 100,
    domain_id: int | None = None,
    scope: Literal["terms", "collections", "collection_management"] | None = None,
):
    # Hierarchy and lookup reads use the same public-only predicate.
    query = c.query("glossary")
    # Public Glossaries need no terms; mixed Collections still require published, visible contents.
    if scope == "collection_management":
        query = query.where(Glossary.is_collection.is_(True))
    elif scope in ("terms", "collections"):
        kinds = (
            ["business_term"]
            if scope == "terms"
            else ["business_object", "business_attribute"]
        )
        contents = (
            c.visibility.ids("business_term")
            .where(
                BusinessTerm.glossary_id == Glossary.id, BusinessTerm.kind.in_(kinds)
            )
            .exists()
        )
        query = query.where(
            or_(Glossary.is_collection.is_(False), contents)
            if scope == "terms"
            else contents
        )
    if domain_id is not None:
        query = query.where(Glossary.domain_id == domain_id)
    return [c.glossary(row) for row in c.db.scalars(query.offset(offset).limit(limit))]


@router.get("/glossaries/{identity}", response_model=GlossaryResponse)
def glossary(identity: int, c: Catalogue):
    # Public children do not expose private parents.
    c.require("glossary", identity)
    return c.glossary(c.record(Glossary, "glossary", identity))


@router.get(
    "/glossaries/{identity}/ancestors", response_model=GlossaryAncestorsResponse
)
def ancestors(identity: int, c: Catalogue):
    # Stop at the first hidden ancestor rather than disclosing its name or identity.
    c.require("glossary", identity)
    result = []
    seen = {identity}
    parent = c.record(Glossary, "glossary", identity).glossary_parent_id
    while parent is not None and parent not in seen:
        seen.add(parent)
        if (
            c.db.scalar(c.visibility.ids("glossary").where(Glossary.id == parent))
            is None
        ):
            return GlossaryAncestorsResponse(
                items=list(reversed(result)), truncated=True
            )
        row = c.record(Glossary, "glossary", parent)
        result.append(row)
        parent = row.glossary_parent_id
    return GlossaryAncestorsResponse(items=list(reversed(result)), truncated=False)


@router.get("/glossaries/{identity}/children", response_model=list[GlossaryResponse])
def children(identity: int, c: Catalogue, offset: Offset = 0, limit: Limit = 25):
    # Hidden descendants contribute neither rows nor counts.
    c.require("glossary", identity)
    return [
        c.glossary(row)
        for row in c.db.scalars(
            c.query("glossary")
            .where(Glossary.glossary_parent_id == identity)
            .offset(offset)
            .limit(limit)
        )
    ]


@router.get("/glossaries/{identity}/terms", response_model=GlossaryTermPageResponse)
def terms(
    identity: int,
    c: Catalogue,
    kinds: Annotated[list[BusinessTermKind] | None, Query()] = None,
    offset: Offset = 0,
    limit: Limit = 25,
    status: str | None = None,
    owner_id: int | None = None,
):
    # Publish only the approved revision, even while authors prepare a working draft.
    c.require("glossary", identity)
    query = c.query("business_term").where(BusinessTerm.glossary_id == identity)
    if kinds:
        query = query.where(BusinessTerm.kind.in_(kinds))
    if status and status != "published":
        query = query.where(false())
    if owner_id is not None:
        query = query.where(BusinessTerm.business_term_owner_id == owner_id)
    return GlossaryTermPageResponse(
        items=[
            c.term(row)
            for row in c.db.scalars(
                query.order_by(BusinessTerm.id).offset(offset).limit(limit)
            )
        ],
        total=c.count(query),
        offset=offset,
        limit=limit,
    )


@router.get(
    "/business-terms", response_model=list[BusinessTermResponse] | BusinessTermPage
)
def all_terms(
    c: Catalogue,
    kinds: Annotated[list[BusinessTermKind] | None, Query()] = None,
    glossary_id: int | None = None,
    archived: bool = False,
    status: str | None = None,
    offset: Offset = 0,
    limit: Limit = 100,
    paged: bool = False,
    origin: Annotated[list[Literal["local", "imported"]] | None, Query()] = None,
    used_in_other_collections: Annotated[list[bool] | None, Query(max_length=2)] = None,
    statuses: Annotated[
        list[Literal["draft", "published", "archived"]] | None, Query()
    ] = None,
    owner_id: Annotated[int | None, Query(gt=0)] = None,
    q: Annotated[str | None, Query(max_length=255)] = None,
    letter: Annotated[str | None, Query(pattern="^[A-Za-z]$")] = None,
    sort: Literal["name-asc", "name-desc"] = "name-asc",
):
    if paged:
        from app.business_terms.catalogue_service import list_page

        if glossary_id is None:
            raise HTTPException(422, "Paged browsing requires a Glossary")
        return list_page(
            c.db,
            None,
            glossary_id,
            q=q,
            archived=archived,
            offset=offset,
            limit=limit,
            kinds=kinds,
            origins=origin,
            used_in_other_collections=used_in_other_collections,
            statuses=statuses,
            owner_id=owner_id,
            letter=letter,
            sort=sort,
            public_catalogue=c,
        )
    # Existing overview/detail components reuse their bounded term lookup without draft leakage.
    query = c.query("business_term")
    if kinds:
        query = query.where(BusinessTerm.kind.in_(kinds))
    if glossary_id is not None:
        c.require("glossary", glossary_id)
        query = query.where(BusinessTerm.glossary_id == glossary_id)
    if archived or (status is not None and status != "published"):
        query = query.where(false())
    return [
        c.term(row)
        for row in c.db.scalars(
            query.order_by(BusinessTerm.id).offset(offset).limit(limit)
        )
    ]


@router.get("/business-terms/{identity}", response_model=BusinessTermResponse)
def term(identity: int, c: Catalogue):
    # Detail and list serialize the same published revision.
    c.require("business_term", identity)
    row = c.record(BusinessTerm, "business_term", identity)
    return enrich_detail(c.db, row, c.term(row), None)


@router.get(
    "/business-terms/{identity}/linked-assets", response_model=LinkedTermAssetPage
)
def linked_term_assets(
    identity: int,
    c: Catalogue,
    offset: Offset = 0,
    limit: Annotated[int, Query(ge=1, le=50)] = 10,
) -> LinkedTermAssetPage:
    """Expose only mappings between publicly discoverable catalogue records."""
    return list_linked_term_assets(c.db, None, identity, offset=offset, limit=limit)


@router.get("/business-terms/{identity}/properties", response_model=list[TermProperty])
def term_properties(identity: int, c: Catalogue):
    # Revision history, author identities and unpublished properties remain authenticated-only.
    c.require("business_term", identity)
    row = c.record(BusinessTerm, "business_term", identity)
    return list(
        c.db.scalars(
            select(BusinessTermRevisionProperty)
            .where(
                BusinessTermRevisionProperty.revision_id
                == row.effective_published_revision_id
            )
            .order_by(BusinessTermRevisionProperty.ordinal)
            .limit(100)
        )
    )


@router.get("/search", response_model=SearchResponse)
def search(
    c: Catalogue,
    q: Annotated[str, Query(min_length=1, max_length=255)],
    entity_type: str | None = None,
    content_types: Annotated[list[str] | None, Query(max_length=8)] = None,
    domain_ids: Annotated[list[int] | None, Query(max_length=100)] = None,
    application_domain_ids: Annotated[list[int] | None, Query(max_length=100)] = None,
    statuses: Annotated[list[str] | None, Query(max_length=50)] = None,
    owner_ids: Annotated[list[int] | None, Query(max_length=100)] = None,
    source_system_ids: Annotated[list[int] | None, Query(max_length=100)] = None,
    offset: Offset = 0,
    limit: Annotated[int, Query(ge=1, le=100)] = 20,
):
    # Search and autocomplete share the same approved corpus; user-directory search is excluded.
    return c.search(
        q,
        entity_type=entity_type,
        content_types=content_types,
        domain_ids=domain_ids,
        application_domain_ids=application_domain_ids,
        statuses=statuses,
        owner_ids=owner_ids,
        source_system_ids=source_system_ids,
        offset=offset,
        limit=limit,
    )


@router.get(
    "/search/suggestions",
    response_model=list[SearchResultItem],
    response_model_exclude_none=True,
)
def search_suggestions(
    c: Catalogue,
    q: Annotated[str, Query(min_length=2, max_length=255)],
    entity_type: SearchEntityType | None = None,
    limit: Annotated[int, Query(ge=1, le=4)] = 4,
    domain_ids: Annotated[list[int] | None, Query(max_length=100)] = None,
    application_domain_ids: Annotated[list[int] | None, Query(max_length=100)] = None,
):
    # Anonymous suggestions use the existing public corpus and its established ordering only.
    if len("".join(q.split())) < 2:
        return []
    # Send only the approved record identity and preview, without unrelated catalogue metadata.
    return [
        SearchResultItem(
            entity_type=item.entity_type,
            id=item.id,
            title=item.title,
            description=item.description,
            entity_subtype=item.entity_subtype,
        )
        for item in c.search(
            q.strip(),
            entity_type=entity_type,
            limit=limit,
            domain_ids=domain_ids,
            application_domain_ids=application_domain_ids,
        ).results
    ]


@router.get("/glossaries/{identity}/graph", response_model=GlossaryGraphResponse)
def glossary_graph(
    identity: int,
    c: Catalogue,
    page_size: Annotated[int, Query(ge=1, le=500)] = 100,
    cursor: str | None = None,
):
    # The existing bounded graph traversal filters both endpoints, counts and cursor pages.
    c.require("glossary", identity)
    return graph_service.get_glossary_graph(
        c.db, identity, None, page_size=page_size, cursor=cursor
    )


@router.get("/business-terms/{identity}/graph", response_model=TermGraphResponse)
def term_graph(
    identity: int,
    c: Catalogue,
    depth: Annotated[int, Query(ge=1, le=3)] = 3,
    direction: str = "both",
    relationship_type_ids: Annotated[list[int] | None, Query(max_length=50)] = None,
    node_limit: Annotated[int, Query(ge=3, le=500)] = 100,
    edge_limit: Annotated[int, Query(ge=1, le=1000)] = 200,
    cursor: str | None = None,
):
    # No private or unpublished neighbor is traversed or counted.
    c.require("business_term", identity)
    if direction not in {"incoming", "outgoing", "both"}:
        raise HTTPException(422, "Invalid graph direction")
    return graph_service.get_graph(
        c.db,
        identity,
        None,
        depth=depth,
        direction=direction,
        relationship_type_ids=relationship_type_ids or [],
        node_limit=node_limit,
        edge_limit=edge_limit,
        cursor=cursor,
    )


@router.get("/assets/source-types", response_model=list[SourceTypeOption])
def asset_source_types(c: Catalogue) -> list[SourceTypeOption]:
    # Public readers see only technology families represented by browsable Assets.
    from app.assets.service import list_asset_source_types

    return list_asset_source_types(c.db)


@router.get("/assets", response_model=AssetPageResponse)
def assets(
    c: Catalogue,
    tag_filter: TagFilters,
    asset_type_ids: Annotated[list[int] | None, Query(max_length=100)] = None,
    statuses: Annotated[list[str] | None, Query(max_length=10)] = None,
    origins: Annotated[list[str] | None, Query(max_length=10)] = None,
    source_system_ids: Annotated[list[int] | None, Query(max_length=100)] = None,
    source_types: Annotated[list[str] | None, Query(max_length=100)] = None,
    data_domain_ids: Annotated[list[int] | None, Query(max_length=100)] = None,
    include_unassigned_domains: bool = False,
    offset: Offset = 0,
    limit: Limit = 25,
    search: str = "",
    asset_type_id: int | None = None,
    status: str | None = None,
):
    # All Assets are discoverable, but connector metadata remains protected.
    from app.assets.service import asset_domain_conditions

    query = c.query("data_asset").where(
        *asset_domain_conditions(data_domain_ids, include_unassigned_domains)
    )
    if tag_filter.ids:
        for identity in tag_filter.ids:
            c.require("tag", identity)
        query = query.where(
            tag_predicate(TagEntityType.DATA_ASSET, Asset.id.expression, tag_filter)
        )
    if asset_type_ids:
        query = query.where(Asset.asset_type_id.in_(asset_type_ids))
    if statuses:
        query = query.where(Asset.status.in_(statuses))
    if origins:
        query = query.where(Asset.origin.in_(origins))
    if source_system_ids:
        query = query.where(false())
    if source_types:
        from app.assets.service import asset_search_conditions

        query = query.where(*asset_search_conditions(source_types=source_types))
    if search:
        query = query.where(Asset.name.icontains(search, autoescape=True))
    if asset_type_id:
        query = query.where(Asset.asset_type_id == asset_type_id)
    if status:
        query = query.where(Asset.status == status)
    return AssetPageResponse(
        items=[
            c.asset(row)
            for row in c.db.scalars(
                query.order_by(Asset.name, Asset.id).offset(offset).limit(limit)
            )
        ],
        total=c.count(query),
    )


@router.get("/assets/{identity}", response_model=AssetDetailRead)
def asset(identity: int, c: Catalogue):
    # All overview cards are readable publicly; writes and connector configuration remain separate operations.
    c.require("data_asset", identity)
    row = c.record(Asset, "data_asset", identity)
    linked_products = c.db.scalars(
        c.query("data_product")
        .join(
            DataProductAsset,
            DataProductAsset.data_product_id == MODELS["data_product"].id,
        )
        .where(DataProductAsset.asset_id == identity)
        .order_by(MODELS["data_product"].id)
    ).all()
    ownership = resolve_ownership(row, c.db)
    assignments = (
        [ownership.effective]
        if ownership.effective is not None
        else ownership.conflicts
    )
    visible_sources = (
        set(
            c.db.scalars(
                c.visibility.ids("data_asset").where(
                    Asset.id.in_([assignment.asset_id for assignment in assignments])
                )
            ).all()
        )
        if assignments
        else set()
    )

    def public_assignment(assignment: AssetOwnerAssignment) -> AssetOwnerAssignment:
        # Public contacts do not grant disclosure of the ancestor that assigned them.
        if assignment.asset_id in visible_sources:
            return assignment
        return assignment.model_copy(update={"asset_id": None, "asset_name": None})

    return AssetDetailRead(
        **c.asset_overview(row).model_dump(),
        hierarchy=read_hierarchy(row, c.db),
        source_system=SourceSystemSummary.model_validate(row.source_system)
        if row.source_system
        else None,
        ownership=ownership.model_copy(
            update={
                "effective": public_assignment(ownership.effective)
                if ownership.effective is not None
                else None,
                "conflicts": [public_assignment(item) for item in ownership.conflicts],
            }
        ),
        data_product=AssetDataProductSummary.model_validate(linked_products[0])
        if linked_products
        else None,
        data_products=[
            AssetDataProductSummary.model_validate(product)
            for product in linked_products
        ],
        asset_type=AssetTypeSummary.model_validate(
            c.db.get(AssetType, row.asset_type_id)
        ),
        attributes=attribute_service.build_attributes(row, c.db),
    )


@router.get("/assets/{identity}/document-fields", response_model=AssetPageResponse)
def public_document_fields(
    identity: int,
    c: Catalogue,
    offset: Offset = 0,
    limit: Annotated[int, Query(ge=1, le=100)] = 100,
):
    # Document structure is another overview card, using the same eligible field inventory as signed-in readers.
    c.require("data_asset", identity)
    page = document_service.fields(identity, c.db, offset, limit)
    return page.model_copy(
        update={"items": [c.asset_overview(row) for row in page.items]}
    )


@router.get("/classifications", response_model=list[ClassificationResponse])
def classifications(c: Catalogue):
    # Reference definitions contain no content counts or protected target identities.
    return list(c.db.scalars(select(Classification).order_by(Classification.rank)))


@router.post(
    "/classifications/effective/batch", response_model=list[EffectiveClassification]
)
def classification_batch(data: BatchRequest, c: Catalogue):
    # Readable source identities and paths are public metadata; only genuinely hidden paths are redacted.
    return public_effective_classifications(c.db, data.targets, c.visibility)


@router.get("/tags", response_model=TagPage)
def public_tags(
    c: Catalogue,
    search: Annotated[str, Query(max_length=255)] = "",
    is_active: bool | None = None,
    offset: Offset = 0,
    limit: Limit = 25,
):
    # Inactive labels never contribute to a public vocabulary or count.
    query = c.query("tag")
    if search:
        query = query.where(Tag.name.icontains(search, autoescape=True))
    if is_active is False:
        query = query.where(false())
    return TagPage(
        items=list(
            c.db.scalars(query.order_by(Tag.name, Tag.id).offset(offset).limit(limit))
        ),
        total=c.count(query),
    )


@router.get("/tags/overview", response_model=TagOverviewPage)
def public_tag_overview(
    c: Catalogue,
    search: Annotated[str, Query(max_length=255)] = "",
    sort: TagOverviewSort = "name",
    offset: Offset = 0,
    limit: Limit = 20,
) -> TagOverviewPage:
    # Both terms of the public count use the approved discovery population.
    return tag_repository.tag_overview(
        c.db,
        c.query("tag"),
        c.visibility.ids("data_asset"),
        search,
        sort,
        offset,
        limit,
    )


@router.get("/tags/{identity}", response_model=TagResponse)
def tag(identity: int, c: Catalogue):
    # A public Tag remains independently classification-governed.
    c.require("tag", identity)
    return c.db.get(Tag, identity)


@router.get("/tags/entities/{entity_type}/{identity}", response_model=TagPage)
def entity_tags(
    entity_type: TagEntityType,
    identity: int,
    c: Catalogue,
    offset: Offset = 0,
    limit: Limit = 25,
):
    # Neither a hidden source nor a hidden Tag is revealed by an assignment.
    c.require(entity_type.value, identity)
    query = c.query("tag").where(
        Tag.id.in_(
            select(TagAssignment.tag_id).where(
                TagAssignment.entity_type == entity_type.value,
                TagAssignment.entity_id == identity,
            )
        )
    )
    return TagPage(
        items=list(c.db.scalars(query.offset(offset).limit(limit))),
        total=c.count(query),
    )


@router.get(
    "/application-domains", response_model=list[PublicApplicationDomainResponse]
)
def application_domains(c: Catalogue, offset: Offset = 0, limit: Limit = 100):
    # Aggregate direct associations without exposing source names or configuration.
    counts = (
        select(
            SourceSystem.application_domain_id,
            func.count(SourceSystem.id).label("source_system_count"),
        )
        .group_by(SourceSystem.application_domain_id)
        .subquery()
    )
    rows = c.db.execute(
        select(ApplicationDomain, func.coalesce(counts.c.source_system_count, 0))
        .outerjoin(counts, counts.c.application_domain_id == ApplicationDomain.id)
        .order_by(ApplicationDomain.id)
        .offset(offset)
        .limit(limit)
    ).all()
    return [
        PublicApplicationDomainResponse(
            **ApplicationDomainResponse.model_validate(domain).model_dump(),
            source_system_count=count,
        )
        for domain, count in rows
    ]


@router.get(
    "/application-domains/{identity}", response_model=PublicApplicationDomainResponse
)
def application_domain(identity: int, c: Catalogue):
    # A missing domain has the same response as in the signed-in API.
    row = c.db.get(ApplicationDomain, identity)
    if row is None:
        raise HTTPException(404, "Application domain not found")
    count = c.db.scalar(
        select(func.count(SourceSystem.id)).where(
            SourceSystem.application_domain_id == identity
        )
    )
    return PublicApplicationDomainResponse(
        **ApplicationDomainResponse.model_validate(row).model_dump(),
        source_system_count=count or 0,
    )


@router.get(
    "/application-domains/{identity}/source-systems",
    response_model=ApplicationDomainSourceSystemPage,
)
def application_domain_source_systems(
    identity: int,
    c: Catalogue,
    offset: Offset = 0,
    limit: Annotated[int, Query(ge=1, le=100)] = 20,
) -> ApplicationDomainSourceSystemPage:
    # Public domain context reveals catalogue identities, never operational configuration.
    return list_domain_source_systems(identity, c.db, offset, limit)


@router.get(
    "/application-domains/{identity}/custodians",
    response_model=ApplicationDomainCustodians,
)
def application_domain_custodians(identity: int, c: Catalogue):
    # The accountable owner and technical custodians are public contacts; nobody can manage anonymously.
    return read_custodians(identity, c.db, None)


@router.get("/use-cases/overview", response_model=UseCaseOverviewPage)
def use_case_portfolio(
    c: Catalogue, filters: Annotated[OverviewFilters, Query()]
) -> UseCaseOverviewPage:
    # One authorized portfolio selection serves both catalogue presentations and all KPIs.
    return overview(
        c.db,
        filters,
        product_visibility=c.visibility.clause("data_product"),
        include_contract_products=False,
    )


@router.get("/use-cases", response_model=UseCasePageResponse)
def use_cases(
    c: Catalogue,
    tag_filter: TagFilters,
    search: Annotated[str, Query(max_length=255)] = "",
    sort: Literal["recent", "name-asc", "name-desc"] = "recent",
    offset: Offset = 0,
    limit: Annotated[int, Query(ge=1, le=100)] = 12,
    domain_ids: Annotated[list[int] | None, Query(max_length=100)] = None,
    statuses: Annotated[
        list[Literal["proposed", "active", "retired"]] | None, Query()
    ] = None,
    types: Annotated[list[Literal["offensive", "defensive"]] | None, Query()] = None,
    strategic_importances: Annotated[
        list[StrategicImportanceFilter] | None, Query()
    ] = None,
    strategic_drivers: Annotated[list[StrategicDriverCode] | None, Query()] = None,
):
    # Use Cases are public business context, including their owners.
    for identity in tag_filter.ids:
        c.require("tag", identity)
    query = c.query("use_case").where(
        *strategy_filters(strategic_importances, strategic_drivers)
    )
    if tag_filter.ids:
        query = query.where(
            tag_predicate(TagEntityType.USE_CASE, UseCase.id.expression, tag_filter)
        )
    if domain_ids:
        query = query.where(UseCase.domain_id.in_(domain_ids))
    if statuses:
        query = query.where(UseCase.status.in_(statuses))
    if types:
        query = query.where(UseCase.type.in_(types))
    term = search.strip()
    if term:
        query = query.where(
            or_(
                strategy_search(term),
                UseCase.name.contains(term, autoescape=True),
                UseCase.description.contains(term, autoescape=True),
                UseCase.business_objective.contains(term, autoescape=True),
            )
        )
    total = c.count(query)
    if sort == "name-asc":
        query = query.order_by(UseCase.name.asc(), UseCase.id.asc())
    elif sort == "name-desc":
        query = query.order_by(UseCase.name.desc(), UseCase.id.desc())
    else:
        query = query.order_by(UseCase.updated_at.desc(), UseCase.id.desc())
    rows = c.db.scalars(query.offset(offset).limit(limit))
    return UseCasePageResponse(
        items=[UseCaseResponse.model_validate(row) for row in rows], total=total
    )


@router.get(
    "/use-cases/strategic-drivers", response_model=list[StrategicDriverResponse]
)
def public_strategic_drivers(c: Catalogue):
    # Controlled motivations contain no restricted Use Case information.
    return list_strategic_drivers(c.db)


@router.get("/use-cases/{identity}", response_model=UseCaseDetailResponse)
def use_case(identity: int, c: Catalogue):
    # Anonymous readers get the Use Case with its public owner and only public Business Terms.
    c.require("use_case", identity)
    row = c.db.get(UseCase, identity)
    if row is None:
        raise HTTPException(404, "Public metadata not found")
    terms = c.db.scalars(
        c.query("business_term")
        .join(
            UseCaseBusinessTerm, UseCaseBusinessTerm.business_term_id == BusinessTerm.id
        )
        .where(UseCaseBusinessTerm.use_case_id == identity)
        .order_by(BusinessTerm.name, BusinessTerm.id)
    )
    return UseCaseDetailResponse(
        **UseCaseResponse.model_validate(row).model_dump(),
        business_terms=[UseCaseBusinessTermResponse.model_validate(t) for t in terms],
        owner=UserIdentity.model_validate(c.db.get_one(User, row.use_case_owner_id)),
        domain=c.domain(c.db.get_one(Domain, row.domain_id)),
    )


@router.get(
    "/use-cases/{identity}/activities", response_model=list[UseCaseActivityResponse]
)
def use_case_activities(identity: int, c: Catalogue) -> list[UseCaseActivityResponse]:
    # Activities and their effective Owners are public context for a readable Use Case.
    return list_activities(identity, c.db, None)


@router.get("/business-terms/{identity}/explorer", response_model=ExplorerGraph)
def business_term_explorer(
    identity: int, c: Catalogue, view: LineageView = "local"
) -> ExplorerGraph:
    # Public Business concepts retain publication and authoritative-reference visibility checks.
    return read_explorer(c.db, None, identity, view)


@router.get("/data-products/{identity}/explorer", response_model=ExplorerGraph)
def data_product_explorer(identity: int, c: Catalogue) -> ExplorerGraph:
    # Explore only published Product entries and their recorded membership evidence.
    return read_product_explorer(c.db, None, identity)


@router.get(
    "/assets/{identity}/business-terms", response_model=list[AssetBusinessTermSummary]
)
def asset_business_terms(identity: int, c: Catalogue) -> list[AssetBusinessTermSummary]:
    """Return readable linked Business Terms for the Asset Overview."""
    return list_asset_business_term_summaries(c.db, None, identity)


@router.get("/assets/{identity}/explorer", response_model=ExplorerGraph)
def asset_explorer(identity: int, c: Catalogue) -> ExplorerGraph:
    # Asset metadata exploration grants no source-data or connection access.
    return read_asset_explorer(c.db, None, identity)


@router.get("/logical-data-models/{identity}/explorer", response_model=ExplorerGraph)
def logical_model_explorer(
    identity: int,
    c: Catalogue,
    entity_id: Annotated[int | None, Query(gt=0)] = None,
    attribute_id: Annotated[int | None, Query(gt=0)] = None,
) -> ExplorerGraph:
    # Published model ancestry bounds both Entity and Attribute starting subjects.
    return read_logical_explorer(c.db, None, identity, entity_id, attribute_id)


@router.get(
    "/logical-data-models/{identity}/entities", response_model=LogicalEntityBrowsePage
)
def logical_explorer_entities(
    identity: int,
    c: Catalogue,
    search: Annotated[str, Query(max_length=255)] = "",
    sort_by: Literal["ordinal", "name"] = "ordinal",
    sort_direction: Literal["asc", "desc"] = "asc",
    offset: Annotated[int, Query(ge=0)] = 0,
    limit: Annotated[int, Query(ge=1, le=100)] = 25,
) -> LogicalEntityBrowsePage:
    # The Explorer's selector pages over published Entities with the existing browse contract.
    return logical_browse.list_logical_entities(
        c.db,
        identity,
        search=search,
        sort_by=sort_by,
        sort_direction=sort_direction,
        offset=offset,
        limit=limit,
    )


@router.get(
    "/logical-data-models/{identity}/attributes",
    response_model=LogicalModelAttributeBrowsePage,
)
def logical_explorer_attributes(
    identity: int,
    c: Catalogue,
    search: Annotated[str, Query(max_length=255)] = "",
    entity_id: Annotated[int | None, Query(gt=0)] = None,
    identifier: LogicalIdentifierFilter = LogicalIdentifierFilter.ALL,
    offset: Annotated[int, Query(ge=0)] = 0,
    limit: Annotated[int, Query(ge=1, le=100)] = 10,
) -> LogicalModelAttributeBrowsePage:
    # Selected Entity context uses published ancestry checks before the graph is requested.
    return logical_browse.list_model_attributes(
        c.db,
        identity,
        search=search,
        entity_id=entity_id,
        identifier=identifier,
        offset=offset,
        limit=limit,
    )


@router.get("/use-cases/{identity}/explorer", response_model=ExplorerGraph)
def use_case_explorer(identity: int, c: Catalogue) -> ExplorerGraph:
    # Public exploration retains publication and private-glossary disclosure rules.
    return read_use_case_explorer(c.db, None, identity)


@router.get(
    "/use-cases/{identity}/business-values",
    response_model=list[BusinessValueResponse],
)
def use_case_business_values(identity: int, c: Catalogue) -> list[BusinessValue]:
    # Saved benefits are public business context only when their parent Use Case is readable.
    c.require("use_case", identity)
    return list(
        c.db.scalars(
            select(BusinessValue)
            .where(BusinessValue.use_case_id == identity)
            .order_by(BusinessValue.id)
        )
    )


@router.get(
    "/use-cases/{identity}/contract-data-products",
    response_model=UseCaseContractDataProductPage,
)
def use_case_contract_data_products(identity: int, c: Catalogue):
    # Data Use Contracts are governed records and are not shown anonymously.
    c.require("use_case", identity)
    return UseCaseContractDataProductPage(items=[], total=0)


@router.get("/users/identities", response_model=list[UserIdentity])
def owner_identities(
    c: Catalogue,
    ids: Annotated[list[int], Query(min_length=1, max_length=100)],
):
    # Public catalogue views look up display identities for their referenced people.
    return get_user_identities(c.db, ids)


@router.get("/users/{identity}", response_model=UserDetailResponse)
def public_user(
    identity: int,
    c: Catalogue,
    preview_limit: Annotated[int, Query(ge=1, le=20)] = 5,
):
    # Public profiles apply catalogue visibility to their responsibilities and ownership lists.
    return read_user_details(identity, c.db, None, preview_limit)


@router.get("/users/{identity}/owned-entities", response_model=UserOwnedEntityPage)
def public_user_owned_entities(
    identity: int,
    c: Catalogue,
    collection: UserOwnedEntityCollection,
    offset: Offset = 0,
    limit: Limit = 25,
):
    return read_user_owned_entities(
        identity, c.db, None, collection=collection, offset=offset, limit=limit
    )


@router.get("/asset-types", response_model=AssetTypePageResponse)
def asset_types(c: Catalogue, offset: Offset = 0, limit: Limit = 100):
    # A configured custom type is disclosed only when represented by an approved Asset.
    query = select(AssetType).where(
        AssetType.is_active.is_(True),
        AssetType.id.in_(
            select(Asset.asset_type_id).where(c.visibility.clause("data_asset"))
        ),
    )
    rows = c.db.scalars(
        query.order_by(AssetType.sort_order).offset(offset).limit(limit)
    )
    items = [
        AssetTypeListItem(
            **AssetTypeRead.model_validate(row).model_dump(),
            asset_count=c.count(
                c.query("data_asset").where(Asset.asset_type_id == row.id)
            ),
        )
        for row in rows
    ]
    return AssetTypePageResponse(
        items=items,
        total=c.count(query),
    )


@router.get(
    "/assets/{identity}/relationships", response_model=AssetRelationshipPageResponse
)
def asset_relationships(
    identity: int,
    c: Catalogue,
    direction: Literal["incoming", "outgoing", "both"] = "outgoing",
    relationship_type_code: Annotated[str | None, Query(max_length=100)] = None,
    target_asset_type_codes: Annotated[list[str] | None, Query(max_length=50)] = None,
    offset: Offset = 0,
    limit: Limit = 25,
):
    # Both endpoints must be approved; arbitrary edge metadata never crosses this boundary.
    c.require("data_asset", identity)
    conditions: list[ColumnElement[bool]] = [
        AssetRelationship.source_asset_id.in_(c.visibility.ids("data_asset")),
        AssetRelationship.target_asset_id.in_(c.visibility.ids("data_asset")),
        *relationship_inventory_filters(
            relationship_type_code, target_asset_type_codes
        ),
    ]
    if direction == "outgoing":
        conditions.append(AssetRelationship.source_asset_id == identity)
    elif direction == "incoming":
        conditions.append(AssetRelationship.target_asset_id == identity)
    else:
        conditions.append(
            (AssetRelationship.source_asset_id == identity)
            | (AssetRelationship.target_asset_id == identity)
        )
    query = select(AssetRelationship).where(*conditions).order_by(AssetRelationship.id)
    rows = list(c.db.scalars(query.offset(offset).limit(limit)))
    # Bulk-load column properties so public child inventories show types and nullability without per-row queries.
    identities = {
        identity
        for row in rows
        for identity in (row.source_asset_id, row.target_asset_id)
    }
    assets = (
        list(c.db.scalars(c.query("data_asset").where(Asset.id.in_(identities))))
        if identities
        else []
    )
    attributes = attribute_service.build_attributes_for_assets(assets, c.db)
    items = [public_asset_relationship(c, row, attributes) for row in rows]
    return AssetRelationshipPageResponse(items=items, total=c.count(query))


@router.get("/assets/{identity}/lineage", response_model=LineageGraphResponse)
def lineage(
    identity: int,
    c: Catalogue,
    direction: Literal["upstream", "downstream", "both"] = "both",
    depth: Annotated[int, Query(ge=1, le=5)] = 3,
    level: Literal["table", "column"] = "table",
):
    # Reuse the topology reader, then retain only connected approved nodes and safe display context.
    c.require("data_asset", identity)
    graph = lineage_service.read_lineage(
        identity, c.db, direction=direction, depth=depth, level=level
    )
    approved = set(
        c.db.scalars(
            c.visibility.ids("data_asset").where(
                Asset.id.in_([n.id for n in graph.nodes])
            )
        )
    )
    edges = [
        edge
        for edge in graph.edges
        if edge.source_asset_id in approved and edge.target_asset_id in approved
    ]
    roots = {
        node.id for node in graph.nodes if node.distance == 0 and node.id in approved
    }

    def public_distances(side: str) -> dict[int, int]:
        # A hidden path must not affect visible reachability, distance or upstream/downstream labels.
        distances = dict.fromkeys(roots, 0)
        frontier = roots
        for hop in range(1, depth + 1):
            following = set()
            for edge in edges:
                origin, destination = (
                    (edge.source_asset_id, edge.target_asset_id)
                    if side == "downstream"
                    else (edge.target_asset_id, edge.source_asset_id)
                )
                if origin in frontier and destination not in distances:
                    distances[destination] = hop
                    following.add(destination)
            frontier = following
        return distances

    upstream = public_distances("upstream") if direction in {"upstream", "both"} else {}
    downstream = (
        public_distances("downstream") if direction in {"downstream", "both"} else {}
    )
    reached = {
        identity: min(
            side[identity] for side in (upstream, downstream) if identity in side
        )
        for identity in upstream.keys() | downstream.keys()
    }
    nodes = [
        node.model_copy(
            update={
                "source_system": None,
                "external_qualified_name": None,
                "catalog": None,
                "schema_context": None,
                "table": None,
                "distance": reached[node.id],
                "direction": "root"
                if node.id in roots
                else (
                    "both"
                    if node.id in upstream and node.id in downstream
                    else "upstream"
                    if node.id in upstream
                    else "downstream"
                ),
            }
        )
        for node in graph.nodes
        if node.id in reached
    ]
    return graph.model_copy(
        update={
            "root_asset": graph.root_asset.model_copy(
                update={"external_qualified_name": None}
            ),
            "nodes": nodes,
            "edges": [
                edge.model_copy(update={"metadata": None})
                for edge in edges
                if edge.source_asset_id in reached and edge.target_asset_id in reached
            ],
            "truncated": len(nodes) >= lineage_service.MAX_LINEAGE_NODES,
        }
    )


@router.get("/critical-data-elements", response_model=CDEPage)
def cdes(c: Catalogue, filters: Annotated[CDEFilters, Query()]):
    # Existing CDE filters operate on an approved-only selection, never the signed-in corpus.
    query = c.query("critical_data_element")
    for field in (
        "business_term_id",
        "data_domain_id",
        "criticality",
        "status",
        "owner_id",
        "steward_id",
        "review_date",
    ):
        value = getattr(filters, field)
        if value is not None:
            query = query.where(getattr(CDE, field) == value)
    if filters.enterprise_only:
        query = query.where(CDE.data_domain_id.is_(None))
    if filters.search:
        query = query.where(
            CDE.business_term_id.in_(
                select(BusinessTerm.id)
                .join(
                    Revision,
                    Revision.id == BusinessTerm.effective_published_revision_id,
                )
                .where(Revision.name.icontains(filters.search, autoescape=True))
            )
        )
    if filters.due_for_review:
        query = query.where(CDE.review_date <= date.today())
    if filters.review_date_from:
        query = query.where(CDE.review_date >= filters.review_date_from)
    if filters.review_date_to:
        query = query.where(CDE.review_date <= filters.review_date_to)
    # Name sorting reads the published identity rather than any confidential working title.
    published_name = (
        select(Revision.name)
        .join(BusinessTerm, BusinessTerm.effective_published_revision_id == Revision.id)
        .where(BusinessTerm.id == CDE.business_term_id)
        .scalar_subquery()
    )
    order = {
        "updated": CDE.updated_at.desc(),
        "review": CDE.review_date.asc(),
        "name-asc": published_name.asc(),
        "name-desc": published_name.desc(),
    }[filters.sort]
    rows = c.db.scalars(
        query.order_by(order, CDE.id).offset(filters.offset).limit(filters.limit)
    )
    return CDEPage(
        items=[public_cde(c, row) for row in rows],
        total=c.count(query),
        offset=filters.offset,
        limit=filters.limit,
    )


def public_cde(c: PublicCatalogue, row: CDE) -> CDEResponse:
    # Existing display properties are read-only and user references contain IDs, never profiles.
    term = c.term(c.record(BusinessTerm, "business_term", row.business_term_id))
    domain = (
        c.db.get(MODELS["domain"], row.data_domain_id)
        if row.data_domain_id
        and c.db.scalar(
            c.visibility.ids("domain").where(Domain.id == row.data_domain_id)
        )
        else None
    )
    return CDEResponse(
        **{
            name: getattr(row, name)
            for name in CDEResponse.model_fields
            if name not in {"business_term", "data_domain"}
        },
        business_term=CatalogueSummary(id=term.id, name=term.name),
        data_domain=CatalogueSummary(id=domain.id, name=domain.name)
        if domain
        else None,
    )


@router.get("/critical-data-elements/statistics", response_model=CDEStatistics)
def cde_statistics(c: Catalogue):
    # Dashboard counts cannot include unapproved or restricted designations.
    query = c.query("critical_data_element")
    total = c.count(query)
    enterprise = c.count(query.where(CDE.data_domain_id.is_(None)))
    return CDEStatistics(
        total=total,
        enterprise=enterprise,
        domain=total - enterprise,
        due_for_review=c.count(query.where(CDE.review_date <= date.today())),
    )


@router.get(
    "/critical-data-elements/{identity}/permissions", response_model=CDEPermissions
)
def cde_permissions(identity: int, c: Catalogue):
    # Anonymous capabilities can never grant management, even for a public designation.
    c.require("critical_data_element", identity)
    return CDEPermissions(edit=False, approve=False, retire=False, reactivate=False)


@router.get("/critical-data-elements/options", response_model=CDEOptions)
def cde_options(c: Catalogue):
    # Browsing never grants designation or enterprise-governance authority.
    return CDEOptions(enterprise=False, domains=[])


@router.get(
    "/critical-data-elements/{identity}/assets", response_model=list[CatalogueSummary]
)
def cde_assets(identity: int, c: Catalogue, offset: Offset = 0, limit: Limit = 25):
    # Published physical mappings are filtered before pagination; hidden Assets have no count or name.
    c.require("critical_data_element", identity)
    pairs = related_asset_pairs().subquery()
    query = c.query("data_asset").where(
        Asset.id.in_(
            select(pairs.c.asset_id).where(
                pairs.c.term_id
                == c.record(CDE, "critical_data_element", identity).business_term_id
            )
        )
    )
    return [
        CatalogueSummary(id=row.id, name=row.name)
        for row in c.db.scalars(query.offset(offset).limit(limit))
    ]


@router.get("/critical-data-elements/{identity}", response_model=CDEResponse)
def cde(identity: int, c: Catalogue):
    # Detail and collection share the same approval/classification policy.
    c.require("critical_data_element", identity)
    return public_cde(c, c.record(CDE, "critical_data_element", identity))


def public_asset_relationship(
    c: PublicCatalogue, row: AssetRelationship, attributes: dict[int, AssetAttributes]
) -> AssetRelationshipRead:
    # Public topology exposes the relationship itself, never custom connector or ownership payloads.
    kind = c.db.get(AssetRelationshipType, row.relationship_type_id)
    assert kind is not None

    def summary(identity: int) -> AssetSummary:
        # Reuse the safe Asset serializer for both approved endpoints.
        asset = c.record(Asset, "data_asset", identity)
        return AssetSummary(
            id=asset.id,
            asset_type_id=asset.asset_type_id,
            name=asset.name,
            display_name=asset.display_name,
            description=asset.description,
            status=asset.status,
            attributes=attributes.get(asset.id),
            asset_type=AssetTypeSummary.model_validate(
                c.db.get(AssetType, asset.asset_type_id)
            ),
        )

    projected_type = AssetRelationshipTypeRead(
        **{
            name: getattr(kind, name)
            for name in AssetRelationshipTypeRead.model_fields
            if name != "constraints"
        },
        constraints=[],
    )
    return AssetRelationshipRead(
        id=row.id,
        relationship_type_id=row.relationship_type_id,
        source_asset_id=row.source_asset_id,
        target_asset_id=row.target_asset_id,
        metadata_json=None,
        relationship_type=projected_type,
        source_asset=summary(row.source_asset_id),
        target_asset=summary(row.target_asset_id),
        created_at=row.created_at,
        updated_at=row.updated_at,
    )


@router.get(
    "/data-products/{identity}/business-terms",
    response_model=list[DataProductBusinessTermResponse],
)
def product_terms(identity: int, c: Catalogue):
    # A published relationship cannot expose a draft or private target.
    c.require("data_product", identity)
    query = (
        select(DataProductBusinessTerm)
        .where(
            DataProductBusinessTerm.data_product_id == identity,
            DataProductBusinessTerm.state == "published",
            DataProductBusinessTerm.business_term_id.in_(
                c.visibility.ids("business_term")
            ),
        )
        .order_by(DataProductBusinessTerm.id)
        .limit(1000)
    )
    items = []
    for row in c.db.scalars(query):
        term = c.term(c.record(BusinessTerm, "business_term", row.business_term_id))
        items.append(
            DataProductBusinessTermResponse(
                **{
                    name: getattr(row, name)
                    for name in DataProductBusinessTermResponse.model_fields
                    if name
                    not in {
                        "business_term_name",
                        "business_term_definition",
                        "glossary_id",
                    }
                },
                business_term_name=term.name,
                business_term_definition=term.definition,
                glossary_id=term.glossary_id,
            )
        )
    return items


@router.get("/source-systems", response_model=PublicSourceSystemPageResponse)
def source_systems(
    c: Catalogue,
    search: Annotated[str, Query(max_length=255)] = "",
    source_types: Annotated[list[str] | None, Query()] = None,
    environments: Annotated[list[str] | None, Query()] = None,
    active: bool | None = None,
    data_domain_id: Annotated[int, Query(gt=0)] | Literal["null"] | None = None,
    application_domain_id: Annotated[int, Query(gt=0)] | Literal["null"] | None = None,
    sort_by: SourceSystemSortKey = "name",
    sort_direction: Literal["asc", "desc"] = "asc",
    offset: Annotated[int, Query(ge=0)] = 0,
    limit: Annotated[int, Query(ge=1, le=100)] = 25,
) -> PublicSourceSystemPageResponse:
    # Public source discovery uses the ordinary filtered metadata list without management scoping.
    page = source_service.list_source_systems(
        c.db,
        search=search,
        source_types=source_types,
        environments=environments,
        active=active,
        data_domain_id=data_domain_id,
        application_domain_id=application_domain_id,
        sort_by=sort_by,
        sort_direction=sort_direction,
        offset=offset,
        limit=limit,
    )

    return PublicSourceSystemPageResponse(
        items=[
            SourceSystemCatalogueRead.model_validate(item, from_attributes=True)
            for item in page.items
        ],
        total=page.total,
    )


@router.get("/classifications/statistics", response_model=list[ClassificationStatistic])
def classification_statistics(c: Catalogue):
    # Only PUBLIC has approved content; restricted definitions never reveal their record counts.
    total = sum(
        c.count(c.query(kind))
        for kind in ("data_product", "data_asset", "critical_data_element", "tag")
    )
    return [
        ClassificationStatistic(
            **ClassificationResponse.model_validate(row).model_dump(),
            effective_count=total if row.code == "PUBLIC" else 0,
        )
        for row in c.db.scalars(select(Classification).order_by(Classification.rank))
    ]


@router.get("/tags/{identity}/results", response_model=SearchResponse)
def tagged_search(
    identity: int,
    c: Catalogue,
    q: str = "",
    entity_type: str | None = None,
    content_types: Annotated[list[str] | None, Query(max_length=8)] = None,
    domain_ids: Annotated[list[int] | None, Query(max_length=100)] = None,
    source_system_ids: Annotated[list[int] | None, Query(max_length=100)] = None,
    owner_ids: Annotated[list[int] | None, Query(max_length=100)] = None,
    statuses: Annotated[list[str] | None, Query(max_length=50)] = None,
    offset: Offset = 0,
    limit: Annotated[int, Query(ge=1, le=100)] = 20,
):
    # A visible Tag does not grant visibility to every resource carrying it.
    c.require("tag", identity)
    return c.search(
        q,
        tag_id=identity,
        domain_ids=domain_ids,
        source_system_ids=source_system_ids,
        owner_ids=owner_ids,
        statuses=statuses,
        entity_type=entity_type,
        content_types=content_types,
        offset=offset,
        limit=limit,
    )


@router.get(
    "/classifications/{code}/entities", response_model=ClassificationDiscoveryPage
)
def classified_search(
    code: str, c: Catalogue, filters: Annotated[ClassificationDiscoveryFilters, Query()]
):
    # Counts and pagination use the same approved-only relation, including PUBLIC Tags.
    code = code.upper().replace("-", "_")
    if code not in {"PUBLIC", "INTERNAL", "CONFIDENTIAL", "HIGHLY_CONFIDENTIAL"}:
        raise HTTPException(404, "Classification not found")
    public = c.search_relation(include_tags=True)
    effective = c.visibility.effective
    query = (
        select(public)
        .join(
            effective,
            (effective.c.target_id == public.c.id)
            & (effective.c.target_type == func.upper(public.c.entity_type)),
        )
        .where(
            public.c.entity_type.in_(
                ["data_product", "data_asset", "critical_data_element", "tag"]
            )
        )
    )
    if code != "PUBLIC":
        query = query.where(false())
    if filters.search:
        query = query.where(
            public.c.title.icontains(filters.search, autoescape=True)
            | public.c.description.icontains(filters.search, autoescape=True)
        )
    if filters.mode == "direct" or filters.classification_origin == "direct":
        query = query.where(
            public.c.id.in_(
                select(ClassificationAssignment.target_id).where(
                    ClassificationAssignment.target_type
                    == func.upper(public.c.entity_type)
                )
            )
        )
    elif filters.classification_origin == "inherited":
        query = query.where(effective.c.is_inherited == 1)
    if filters.domain_ids:
        query = query.where(public.c.domain_id.in_(filters.domain_ids))
    if filters.source_system_ids or filters.owner_ids:
        query = query.where(false())
    if filters.asset_types:
        query = query.where(
            public.c.entity_type == "data_asset",
            public.c.id.in_(
                select(Asset.id)
                .join(AssetType, AssetType.id == Asset.asset_type_id)
                .where(AssetType.code.in_(filters.asset_types))
            ),
        )
    base = query.subquery()
    grouped = dict(
        c.db.execute(
            select(base.c.entity_type, func.count()).group_by(base.c.entity_type)
        ).all()
    )
    if filters.entity_type:
        query = query.where(public.c.entity_type == filters.entity_type)
    if filters.content_types:
        query = query.where(public.c.entity_type.in_(filters.content_types))
    order = {
        "updated": public.c.updated_at.desc(),
        "name-asc": public.c.title.asc(),
        "name-desc": public.c.title.desc(),
    }[filters.sort]
    rows = c.db.execute(
        query.order_by(order, public.c.id).offset(filters.offset).limit(filters.limit)
    ).mappings()
    # Only approved context names appear in filter options; personal/source facets stay absent.
    domain_options = [
        SearchFilterOption(id=identity, label=name, count=count)
        for identity, name, count in c.db.execute(
            select(Domain.id, Domain.name, func.count())
            .join(base, base.c.domain_id == Domain.id)
            .where(c.visibility.clause("domain"))
            .group_by(Domain.id, Domain.name)
            .order_by(Domain.name)
        )
    ]
    asset_options = [
        SearchStatusOption(value=code, count=count)
        for code, count in c.db.execute(
            select(AssetType.code, func.count())
            .join(Asset, Asset.asset_type_id == AssetType.id)
            .join(base, (base.c.id == Asset.id) & (base.c.entity_type == "data_asset"))
            .group_by(AssetType.code)
            .order_by(AssetType.code)
        )
    ]
    return ClassificationDiscoveryPage(
        query=filters.search,
        total=c.count(query),
        counts=ClassificationDiscoveryCounts(
            data_assets=grouped.get("data_asset", 0),
            data_products=grouped.get("data_product", 0),
            critical_data_elements=grouped.get("critical_data_element", 0),
            tags=grouped.get("tag", 0),
            business_terms=0,
            domains=0,
            use_cases=0,
            glossaries=0,
            users=0,
        ),
        results=[
            ClassifiedResultItem(
                **dict(row),
                effective_classification="PUBLIC",
                direct_classification="PUBLIC"
                if c.db.scalar(
                    select(ClassificationAssignment.id).where(
                        ClassificationAssignment.target_type
                        == row["entity_type"].upper(),
                        ClassificationAssignment.target_id == row["id"],
                    )
                )
                is not None
                else None,
                is_inherited=bool(
                    c.db.scalar(
                        select(effective.c.is_inherited).where(
                            effective.c.target_type == row["entity_type"].upper(),
                            effective.c.target_id == row["id"],
                        )
                    )
                ),
            )
            for row in rows
        ],
        facets=ClassificationDiscoveryFacets(
            domains=domain_options,
            source_systems=[],
            owners=[],
            statuses=[],
            asset_types=asset_options,
        ),
    )


def public_relationship_query(c: PublicCatalogue):
    # Published assertions disclose neither working revisions nor pending retirement intentions.
    return select(TermRelationship).where(
        TermRelationship.state == "published",
        TermRelationship.subject_term_id.in_(c.visibility.ids("business_term")),
        TermRelationship.object_term_id.in_(c.visibility.ids("business_term")),
        TermRelationship.owning_glossary_id.in_(c.visibility.ids("glossary")),
    )


def public_relationship(
    c: PublicCatalogue,
    row: TermRelationship,
    direction: Literal["incoming", "outgoing"],
):
    # Names come from the same approved snapshots as the entity pages and graph nodes.
    subject = c.term(c.record(BusinessTerm, "business_term", row.subject_term_id))
    target = c.term(c.record(BusinessTerm, "business_term", row.object_term_id))
    kind = c.db.get(TermRelationshipType, row.relationship_type_id)
    assert kind is not None
    return RelationshipResponse(
        **{
            name: getattr(row, name)
            for name in RelationshipResponse.model_fields
            if name in TermRelationship.__table__.c
        },
        direction=direction,
        subject_name=subject.name,
        subject_glossary_id=subject.glossary_id,
        object_name=target.name,
        object_glossary_id=target.glossary_id,
        type_key=kind.key,
        type_label=kind.label,
        type_inverse_label=kind.inverse_label,
    ).model_copy(
        update={
            "pending_retirement": False,
            "introduced_revision_id": None,
            "retired_revision_id": None,
        }
    )


@router.get(
    "/glossaries/{identity}/relationship-types",
    response_model=list[RelationshipTypeResponse],
)
def public_relationship_types(identity: int, c: Catalogue):
    # Only types used by approved relationships are public reference context, not draft type configuration.
    c.require("glossary", identity)
    visible = (
        public_relationship_query(c)
        .where(TermRelationship.owning_glossary_id == identity)
        .subquery()
    )
    return list(
        c.db.scalars(
            select(TermRelationshipType)
            .where(TermRelationshipType.id.in_(select(visible.c.relationship_type_id)))
            .order_by(TermRelationshipType.key)
        )
    )


@router.get(
    "/glossaries/{identity}/relationships", response_model=RelationshipPageResponse
)
def public_glossary_relationships(
    identity: int,
    c: Catalogue,
    direction: Literal["incoming", "outgoing", "both"] = "both",
    state: str | None = None,
    relationship_type_id: int | None = None,
    subject: str = "",
    target: str = "",
    offset: Offset = 0,
    limit: Limit = 25,
):
    # Scope and pagination mirror the existing collection while restricting both ends before counting.
    c.require("glossary", identity)
    outgoing = TermRelationship.owning_glossary_id == identity
    incoming = (
        TermRelationship.object_term_id.in_(
            select(BusinessTerm.id).where(BusinessTerm.glossary_id == identity)
        )
    ) & (TermRelationship.owning_glossary_id != identity)
    query = public_relationship_query(c).where(
        {"incoming": incoming, "outgoing": outgoing, "both": incoming | outgoing}[
            direction
        ]
    )
    if state and state != "published":
        query = query.where(false())
    if relationship_type_id is not None:
        query = query.where(
            TermRelationship.relationship_type_id == relationship_type_id
        )
    for column, text in [
        (TermRelationship.subject_term_id, subject),
        (TermRelationship.object_term_id, target),
    ]:
        if text:
            query = query.where(
                column.in_(
                    select(BusinessTerm.id)
                    .join(
                        Revision,
                        Revision.id == BusinessTerm.effective_published_revision_id,
                    )
                    .where(Revision.name.icontains(text, autoescape=True))
                )
            )
    rows = c.db.scalars(query.order_by(TermRelationship.id).offset(offset).limit(limit))
    return RelationshipPageResponse(
        items=[
            public_relationship(
                c, row, "outgoing" if row.owning_glossary_id == identity else "incoming"
            )
            for row in rows
        ],
        total=c.count(query),
        offset=offset,
        limit=limit,
    )


@router.get(
    "/business-terms/{identity}/relationships",
    response_model=list[RelationshipResponse],
)
def public_term_relationships(
    identity: int,
    c: Catalogue,
    direction: Literal["incoming", "outgoing", "both"] = "both",
    offset: Offset = 0,
    limit: Limit = 200,
):
    # Term-local lists share published visibility and do not expose pending drafts/history.
    c.require("business_term", identity)
    outgoing, incoming = (
        TermRelationship.subject_term_id == identity,
        TermRelationship.object_term_id == identity,
    )
    query = public_relationship_query(c).where(
        {"incoming": incoming, "outgoing": outgoing, "both": incoming | outgoing}[
            direction
        ]
    )
    return [
        public_relationship(
            c, row, "outgoing" if row.subject_term_id == identity else "incoming"
        )
        for row in c.db.scalars(
            query.order_by(TermRelationship.id).offset(offset).limit(limit)
        )
    ]
