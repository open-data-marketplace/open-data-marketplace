from typing import Annotated, Literal

from fastapi import (
    APIRouter,
    Depends,
    HTTPException,
    Query,
    Response,
    status,
)
from pydantic import Field

import app.business_terms.comparison as revision_comparison
import app.business_terms.service as business_term_service
from app.business_terms import (
    asset_mapping_service,
    catalogue_service,
    detail_service,
    logical_mapping_service,
    reference_service,
)
from app.business_terms.ai_suggestions import (
    AiBusinessTermsRequest,
    AiBusinessTermSuggestionsResponse,
    BulkBusinessTermsRequest,
    create_suggested_business_terms,
    suggest_business_terms,
)
from app.business_terms.definition_suggestions import suggest_definition
from app.business_terms.explorer import (
    ExplorerGraph,
    read_business_linkage,
    read_explorer,
)
from app.business_terms.linkage_schemas import (
    BUSINESS_LINKAGE_EXAMPLES,
    BusinessLinkageErrorResponse,
    BusinessLinkageResponse,
)
from app.business_terms.logical_mapping_schemas import (
    BusinessLogicalEditor,
    BusinessLogicalOption,
    BusinessLogicalUpdate,
)
from app.business_terms.models.term import BusinessTerm
from app.business_terms.schemas import (
    BusinessConceptImport,
    BusinessReferenceAvailability,
    BusinessReferenceDefinitionUpdate,
    BusinessReferenceTargets,
    BusinessTermCreate,
    BusinessTermKind,
    BusinessTermPage,
    BusinessTermResponse,
    BusinessTermSearchResult,
    CollectionReferenceImport,
    CollectionReferenceImportResult,
    DefinitionSuggestionRequest,
    DefinitionSuggestionResponse,
    PublishRequest,
    RevisionComparisonResponse,
    RevisionDetailResponse,
    RevisionSummaryResponse,
    WorkingRevisionWrite,
)
from app.core.dependencies import DatabaseSession, IfMatch, get_current_user
from app.tags.filtering import TagFilters
from app.users.model import User

router = APIRouter()


@router.get(
    "/glossaries/{glossary_id}/reference-targets",
    response_model=BusinessReferenceTargets,
)
def collection_reference_targets(
    glossary_id: int,
    db: DatabaseSession,
    current_user: Annotated[User, Depends(get_current_user)],
    search: Annotated[str, Query(max_length=255)] = "",
    offset: Annotated[int, Query(ge=0)] = 0,
    limit: Annotated[int, Query(ge=1, le=100)] = 20,
) -> BusinessReferenceTargets:
    return reference_service.list_collection_reference_targets(
        db, glossary_id, current_user, search, offset, limit
    )


@router.post(
    "/glossaries/{glossary_id}/business-references/import-collection",
    response_model=CollectionReferenceImportResult,
)
def import_collection_references(
    glossary_id: int,
    data: CollectionReferenceImport,
    db: DatabaseSession,
    current_user: Annotated[User, Depends(get_current_user)],
) -> CollectionReferenceImportResult:
    return reference_service.create_collection_references(
        db, glossary_id, data.source_collection_id, current_user
    )


@router.get(
    "/business-terms/{term_id}/reference-availability",
    response_model=BusinessReferenceAvailability,
)
def business_reference_availability(
    term_id: int,
    db: DatabaseSession,
    current_user: Annotated[User, Depends(get_current_user)],
) -> BusinessReferenceAvailability:
    return BusinessReferenceAvailability(
        can_create_virtual_reference=reference_service.reference_available(
            db, term_id, current_user
        )
    )


@router.get(
    "/business-terms/{term_id}/reference-targets",
    response_model=BusinessReferenceTargets,
)
def business_reference_targets(
    term_id: int,
    db: DatabaseSession,
    current_user: Annotated[User, Depends(get_current_user)],
    search: Annotated[str, Query(max_length=255)] = "",
    offset: Annotated[int, Query(ge=0)] = 0,
    limit: Annotated[int, Query(ge=1, le=100)] = 20,
) -> BusinessReferenceTargets:
    return reference_service.list_reference_targets(
        db, term_id, current_user, search, offset, limit
    )


@router.post(
    "/glossaries/{glossary_id}/business-references",
    response_model=BusinessTermResponse,
    status_code=status.HTTP_201_CREATED,
)
def import_business_reference(
    glossary_id: int,
    data: BusinessConceptImport,
    response: Response,
    db: DatabaseSession,
    current_user: Annotated[User, Depends(get_current_user)],
) -> BusinessTerm:
    # A Collection-local identity shares meaning without importing descendants or source links.
    return with_etag(
        reference_service.create_reference(
            db, glossary_id, data.referenced_business_concept_id, current_user
        ),
        response,
    )


@router.delete(
    "/business-terms/{term_id}/reference",
    status_code=status.HTTP_204_NO_CONTENT,
)
def remove_business_reference(
    term_id: int,
    db: DatabaseSession,
    current_user: Annotated[User, Depends(get_current_user)],
    if_match: IfMatch = None,
) -> Response:
    # Removing a local import never removes its authoritative definition.
    reference_service.remove_reference(
        db, term_id, current_user, business_term_service.parse_if_match(if_match)
    )
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.patch(
    "/business-terms/{term_id}/reference",
    response_model=BusinessTermResponse,
)
def update_business_reference_definition(
    term_id: int,
    data: BusinessReferenceDefinitionUpdate,
    response: Response,
    db: DatabaseSession,
    current_user: Annotated[User, Depends(get_current_user)],
    if_match: IfMatch = None,
) -> BusinessTerm:
    # Reference editing accepts no inherited metadata or local relationship changes.
    return with_etag(
        reference_service.update_definition(
            db,
            term_id,
            data.definition,
            current_user,
            business_term_service.parse_if_match(if_match),
        ),
        response,
    )


@router.get(
    "/business-terms/{term_id}/linkage",
    response_model=BusinessLinkageResponse,
    tags=["Business layer"],
    summary="Read explicit Business layer semantic linkage",
    description="Complete authorized Business Object→Logical Entity→Table/View or Business Attribute→Logical Attribute→Column mappings. Parents are context only. Layout is computed by the browser.",
    responses={
        200: {"content": {"application/json": {"examples": BUSINESS_LINKAGE_EXAMPLES}}},
        401: {
            "model": BusinessLinkageErrorResponse,
            "description": "A signed-in catalogue reader is required.",
        },
        404: {
            "model": BusinessLinkageErrorResponse,
            "description": "The business concept does not exist or is not readable.",
        },
        422: {
            "model": BusinessLinkageErrorResponse,
            "description": "Unsupported business kind or the complete graph exceeds configured limits.",
        },
    },
)
def business_term_linkage(
    term_id: int,
    db: DatabaseSession,
    current_user: Annotated[User, Depends(get_current_user)],
) -> BusinessLinkageResponse:
    # Stable Business Term identity anchors the three-lane contract, independently of revisions.
    return read_business_linkage(db, current_user, term_id)


@router.get("/business-terms/{term_id}/explorer", response_model=ExplorerGraph)
def business_term_explorer(
    term_id: int,
    db: DatabaseSession,
    current_user: Annotated[User, Depends(get_current_user)],
    view: Literal["local", "cross_domain"] = "local",
) -> ExplorerGraph:
    # Explore one readable Business concept without changing existing catalogue contracts.
    return read_explorer(db, current_user, term_id, view)


@router.get(
    "/business-terms/{term_id}/linked-assets",
    response_model=asset_mapping_service.LinkedTermAssetPage,
)
def read_linked_term_assets(
    term_id: int,
    db: DatabaseSession,
    current_user: Annotated[User, Depends(get_current_user)],
    offset: Annotated[int, Query(ge=0)] = 0,
    limit: Annotated[int, Query(ge=1, le=50)] = 10,
) -> asset_mapping_service.LinkedTermAssetPage:
    """List Asset mappings for a reader of the Business Term overview."""
    return asset_mapping_service.list_linked_term_assets(
        db, current_user, term_id, offset=offset, limit=limit
    )


@router.get(
    "/business-terms/{term_id}/asset-mappings",
    response_model=list[asset_mapping_service.TermAssetMappingRead],
)
def list_term_asset_mappings(
    term_id: int,
    db: DatabaseSession,
    current_user: Annotated[User, Depends(get_current_user)],
) -> list[asset_mapping_service.TermAssetMappingRead]:
    """Expose only explicit mappings for a readable Business Term."""
    return asset_mapping_service.list_mappings(db, current_user, term_id)


@router.post(
    "/business-terms/{term_id}/asset-mappings",
    response_model=asset_mapping_service.TermAssetMappingRead,
    status_code=status.HTTP_201_CREATED,
)
def create_term_asset_mapping(
    term_id: int,
    data: asset_mapping_service.TermAssetMappingCreate,
    db: DatabaseSession,
    current_user: Annotated[User, Depends(get_current_user)],
) -> asset_mapping_service.TermAssetMappingRead:
    """Save an explicit Term–Asset meaning under Term governance authority."""
    return asset_mapping_service.create_mapping(db, current_user, term_id, data)


@router.get(
    "/business-terms/{term_id}/asset-mapping-picker",
    response_model=asset_mapping_service.TermAssetPickerPage,
)
def read_term_asset_picker(
    term_id: int,
    db: DatabaseSession,
    current_user: Annotated[User, Depends(get_current_user)],
    linked: bool = False,
    search: Annotated[str, Query(max_length=255)] = "",
    asset_type_id: Annotated[int | None, Query(gt=0)] = None,
    offset: Annotated[int, Query(ge=0)] = 0,
    limit: Annotated[int, Query(ge=1, le=50)] = 20,
) -> asset_mapping_service.TermAssetPickerPage:
    """Search the exact Assets available to link to this Term."""
    return asset_mapping_service.list_picker_assets(
        db,
        current_user,
        term_id,
        linked=linked,
        search=search,
        asset_type_id=asset_type_id,
        offset=offset,
        limit=limit,
    )


@router.post(
    "/business-terms/{term_id}/asset-mapping-picker",
    response_model=list[asset_mapping_service.TermAssetMappingRead],
    status_code=status.HTTP_201_CREATED,
)
def add_term_asset_selection(
    term_id: int,
    selection: asset_mapping_service.TermAssetSelection,
    db: DatabaseSession,
    current_user: Annotated[User, Depends(get_current_user)],
) -> list[asset_mapping_service.TermAssetMappingRead]:
    """Save all selected explicit mappings together."""
    return asset_mapping_service.create_picker_mappings(
        db, current_user, term_id, selection
    )


@router.delete(
    "/business-terms/{term_id}/asset-mappings/{asset_id}",
    status_code=status.HTTP_204_NO_CONTENT,
)
def delete_term_asset_mapping(
    term_id: int,
    asset_id: int,
    db: DatabaseSession,
    current_user: Annotated[User, Depends(get_current_user)],
) -> Response:
    """Remove one governed assertion without changing source records."""
    asset_mapping_service.remove_mapping(db, current_user, term_id, asset_id)
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.post(
    "/glossaries/{glossary_id}/business-terms/ai-suggestions",
    response_model=AiBusinessTermSuggestionsResponse,
)
def suggest_glossary_business_terms(
    glossary_id: int,
    data: AiBusinessTermsRequest,
    db: DatabaseSession,
    current_user: Annotated[User, Depends(get_current_user)],
) -> AiBusinessTermSuggestionsResponse:
    return suggest_business_terms(db, glossary_id, data, current_user)


@router.post(
    "/glossaries/{glossary_id}/business-terms/bulk",
    response_model=list[BusinessTermResponse],
    status_code=status.HTTP_201_CREATED,
)
def create_glossary_business_terms(
    glossary_id: int,
    data: BulkBusinessTermsRequest,
    db: DatabaseSession,
    current_user: Annotated[User, Depends(get_current_user)],
) -> list[BusinessTerm]:
    return create_suggested_business_terms(db, glossary_id, data, current_user)


@router.post(
    "/business-terms/suggest-definition", response_model=DefinitionSuggestionResponse
)
def suggest_business_term_definition(
    data: DefinitionSuggestionRequest,
    db: DatabaseSession,
    current_user: Annotated[User, Depends(get_current_user)],
) -> DefinitionSuggestionResponse:
    # Draft a definition without creating a term or changing any saved revision.
    return suggest_definition(db, data, current_user)


def with_etag(term: BusinessTerm, response: Response) -> BusinessTerm:
    response.headers["ETag"] = business_term_service.etag_for(term)
    return term


@router.post(
    "/business-terms",
    response_model=BusinessTermResponse,
    status_code=status.HTTP_201_CREATED,
)
def create_business_term(
    data: BusinessTermCreate,
    response: Response,
    db: DatabaseSession,
    current_user: Annotated[User, Depends(get_current_user)],
) -> BusinessTerm:
    return with_etag(
        business_term_service.create_term(db, data, current_user), response
    )


@router.get(
    "/business-terms",
    response_model=list[BusinessTermResponse]
    | list[BusinessTermSearchResult]
    | BusinessTermPage,
)
def list_business_terms(
    db: DatabaseSession,
    current_user: Annotated[User, Depends(get_current_user)],
    tag_filter: TagFilters,
    glossary_id: Annotated[int | None, Query(gt=0)] = None,
    q: Annotated[str | None, Query(max_length=255)] = None,
    archived: bool | None = None,
    exclude_id: Annotated[int | None, Query(gt=0)] = None,
    compact: bool = False,
    kinds: Annotated[list[BusinessTermKind] | None, Query()] = None,
    paged: bool = False,
    origin: Annotated[list[Literal["local", "imported"]] | None, Query()] = None,
    used_in_other_collections: Annotated[list[bool] | None, Query(max_length=2)] = None,
    statuses: Annotated[
        list[Literal["draft", "published", "archived"]] | None, Query()
    ] = None,
    owner_id: Annotated[int | None, Query(gt=0)] = None,
    letter: Annotated[str | None, Query(pattern="^[A-Za-z]$")] = None,
    sort: Literal["name-asc", "name-desc"] = "name-asc",
    offset: Annotated[int, Query(ge=0)] = 0,
    limit: Annotated[int, Query(ge=1, le=1000)] = 100,
) -> list[BusinessTerm] | list[BusinessTermSearchResult] | BusinessTermPage:
    if paged:
        if glossary_id is None or compact:
            raise HTTPException(
                422, "Paged browsing requires a Glossary and full items"
            )
        return catalogue_service.list_page(
            db,
            current_user,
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
            tag_filter=tag_filter,
            exclude_id=exclude_id,
        )
    return business_term_service.list_business_terms(
        db,
        current_user,
        glossary_id,
        q,
        archived,
        offset,
        limit,
        tag_filter=tag_filter,
        exclude_term_id=exclude_id,
        compact=compact,
        kinds=kinds,
        origins=origin,
    )


@router.get(
    "/business-terms/relationship-targets",
    response_model=list[BusinessTermResponse],
    summary="Search relationship target Business Terms",
    description=(
        "Search one or more eligible target Glossaries. Repeat target_glossary_id "
        "for multiple external Glossaries; the source Glossary is always included."
    ),
)
def search_relationship_target_terms(
    db: DatabaseSession,
    current_user: Annotated[User, Depends(get_current_user)],
    source_term_id: Annotated[int, Query(gt=0)],
    target_glossary_id: Annotated[
        list[Annotated[int, Field(gt=0)]],
        Query(
            default_factory=list,
            description=(
                "Repeat for each external target Glossary. The source Glossary is "
                "included automatically and may be omitted."
            ),
        ),
    ],
    q: Annotated[str | None, Query(max_length=255)] = None,
    archived: bool = False,
    relationship_type_id: Annotated[int | None, Query(gt=0)] = None,
    offset: Annotated[int, Query(ge=0)] = 0,
    limit: Annotated[int, Query(ge=1, le=100)] = 20,
) -> list[BusinessTerm]:
    return business_term_service.search_relationship_target_terms(
        db,
        source_term_id,
        target_glossary_id,
        q,
        archived,
        offset,
        limit,
        current_user,
        relationship_type_id,
    )


@router.get("/business-terms/{term_id}", response_model=BusinessTermResponse)
def read_business_term(
    term_id: int,
    response: Response,
    db: DatabaseSession,
    current_user: Annotated[User, Depends(get_current_user)],
) -> BusinessTermResponse:
    term = business_term_service.read_business_term(term_id, db, current_user)
    with_etag(term, response)
    return detail_service.enrich_detail(
        db, term, BusinessTermResponse.model_validate(term), current_user
    )


@router.get(
    "/business-terms/{term_id}/published", response_model=RevisionDetailResponse
)
def read_published_revision(
    term_id: int,
    db: DatabaseSession,
    current_user: Annotated[User, Depends(get_current_user)],
) -> RevisionDetailResponse:
    return business_term_service.get_published_revision(db, term_id, current_user)[1]


@router.get("/business-terms/{term_id}/working", response_model=RevisionDetailResponse)
def read_working_revision(
    term_id: int,
    db: DatabaseSession,
    current_user: Annotated[User, Depends(get_current_user)],
) -> RevisionDetailResponse:
    return business_term_service.get_working_revision(db, term_id, current_user)[1]


@router.put("/business-terms/{term_id}/working", response_model=BusinessTermResponse)
def save_working_revision(
    term_id: int,
    data: WorkingRevisionWrite,
    response: Response,
    db: DatabaseSession,
    current_user: Annotated[User, Depends(get_current_user)],
    if_match: IfMatch = None,
) -> BusinessTerm:
    term = business_term_service.save_working_revision(
        db, term_id, data, current_user, business_term_service.parse_if_match(if_match)
    )
    return with_etag(term, response)


@router.post(
    "/business-terms/{term_id}/working/publish", response_model=BusinessTermResponse
)
def publish_working_revision(
    term_id: int,
    data: PublishRequest,
    response: Response,
    db: DatabaseSession,
    current_user: Annotated[User, Depends(get_current_user)],
    if_match: IfMatch = None,
) -> BusinessTerm:
    term = business_term_service.publish_working_revision(
        db,
        term_id,
        data.revision_id,
        current_user,
        business_term_service.parse_if_match(if_match),
    )
    return with_etag(term, response)


@router.delete("/business-terms/{term_id}/working", response_model=BusinessTermResponse)
def discard_working_revision(
    term_id: int,
    response: Response,
    db: DatabaseSession,
    current_user: Annotated[User, Depends(get_current_user)],
    if_match: IfMatch = None,
) -> BusinessTerm:
    term = business_term_service.discard_working_revision(
        db, term_id, current_user, business_term_service.parse_if_match(if_match)
    )
    return with_etag(term, response)


@router.post("/business-terms/{term_id}/archive", response_model=BusinessTermResponse)
def archive_business_term(
    term_id: int,
    response: Response,
    db: DatabaseSession,
    current_user: Annotated[User, Depends(get_current_user)],
    if_match: IfMatch = None,
) -> BusinessTerm:
    term = business_term_service.set_archived(
        db, term_id, True, current_user, business_term_service.parse_if_match(if_match)
    )
    return with_etag(term, response)


@router.post("/business-terms/{term_id}/restore", response_model=BusinessTermResponse)
def restore_business_term(
    term_id: int,
    response: Response,
    db: DatabaseSession,
    current_user: Annotated[User, Depends(get_current_user)],
    if_match: IfMatch = None,
) -> BusinessTerm:
    term = business_term_service.set_archived(
        db, term_id, False, current_user, business_term_service.parse_if_match(if_match)
    )
    return with_etag(term, response)


@router.get(
    "/business-terms/{term_id}/revisions",
    response_model=list[RevisionSummaryResponse],
)
def list_term_revisions(
    term_id: int,
    db: DatabaseSession,
    current_user: Annotated[User, Depends(get_current_user)],
) -> list[RevisionSummaryResponse]:
    return business_term_service.list_revisions(db, term_id, current_user)


@router.get(
    "/business-terms/{term_id}/revisions/{revision_id}",
    response_model=RevisionDetailResponse,
)
def read_term_revision(
    term_id: int,
    revision_id: int,
    db: DatabaseSession,
    current_user: Annotated[User, Depends(get_current_user)],
) -> RevisionDetailResponse:
    return business_term_service.get_revision(db, term_id, revision_id, current_user)


@router.get(
    "/business-terms/{term_id}/revisions/{revision_id}/comparison",
    response_model=RevisionComparisonResponse,
    summary="Compare a Business Term revision with its next revision",
    description=(
        "Compares the revision with the immediately following revision the caller "
        "may read. Readers who cannot manage the term only see published revisions."
    ),
)
def compare_term_revision(
    term_id: int,
    revision_id: int,
    db: DatabaseSession,
    current_user: Annotated[User, Depends(get_current_user)],
) -> RevisionComparisonResponse:
    return revision_comparison.compare_with_next_revision(
        db, term_id, revision_id, current_user
    )


@router.get(
    "/business-terms/{term_id}/logical-link", response_model=BusinessLogicalEditor
)
def business_logical_editor(
    term_id: int,
    db: DatabaseSession,
    current_user: Annotated[User, Depends(get_current_user)],
) -> BusinessLogicalEditor:
    # Business editors read the canonical representation also maintained from logical detail pages.
    return logical_mapping_service.read_editor(db, current_user, term_id)


@router.get(
    "/business-terms/{term_id}/logical-link/options",
    response_model=list[BusinessLogicalOption],
)
def business_logical_options(
    term_id: int,
    db: DatabaseSession,
    current_user: Annotated[User, Depends(get_current_user)],
    layer: Literal["model", "logical"],
    search: Annotated[str, Query(max_length=255)] = "",
    model_id: Annotated[int | None, Query(gt=0)] = None,
) -> list[BusinessLogicalOption]:
    # Model scope narrows Entity or Attribute candidates without creating a container relationship.
    return logical_mapping_service.search_options(
        db, current_user, term_id, layer=layer, search=search, model_id=model_id
    )


@router.put(
    "/business-terms/{term_id}/logical-link", response_model=BusinessLogicalEditor
)
def update_business_logical_link(
    term_id: int,
    payload: BusinessLogicalUpdate,
    db: DatabaseSession,
    current_user: Annotated[User, Depends(get_current_user)],
) -> BusinessLogicalEditor:
    # Only a single nullable logical selection is writable through this resource.
    return logical_mapping_service.update_link(db, current_user, term_id, payload)
