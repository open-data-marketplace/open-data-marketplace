from datetime import datetime
from typing import Annotated, Literal

from fastapi import (
    APIRouter,
    Depends,
    HTTPException,
    Query,
    Request,
    Response,
    status,
)

import app.business_terms.service as business_term_service
from app.assets.model import AssetStatus
from app.authorization.contribution_catalogue import ContributionGroup
from app.authorization.experience_access import request_allows_experience
from app.business_terms.explorer import ExplorerGraph, read_product_explorer
from app.business_terms.models.term import BusinessTerm
from app.business_terms.schemas import BusinessTermResponse
from app.core.dependencies import DatabaseSession, IfMatch, get_current_user
from app.data_products import service, successor_service
from app.data_products.definition_suggestions import suggest_definition
from app.data_products.discovery import (
    DataProductQualityStatus,
    DataProductSort,
    discover_data_products,
)
from app.data_products.model import DataProduct
from app.data_products.okf_assets import DataFormat
from app.data_products.publication_service import readable_product
from app.data_products.review import retry_review
from app.data_products.review_read import (
    ProductReviewPage,
    read_current_review_score,
    read_reviews,
)
from app.data_products.schemas import (
    AvailableDataProductAssetPageResponse,
    DataProductApiCreate,
    DataProductApiUpdate,
    DataProductAssetLinkRequest,
    DataProductAssetPageResponse,
    DataProductAssetResponse,
    DataProductBusinessTermLinkRequest,
    DataProductBusinessTermResponse,
    DataProductCreate,
    DataProductDefinitionSuggestionRequest,
    DataProductDefinitionSuggestionResponse,
    DataProductDetailResponse,
    DataProductDiscoveryPage,
    DataProductOwnershipAcknowledgement,
    DataProductOwnershipTaskPage,
    DataProductOwnershipTaskSummary,
    DataProductOwnerTransferRequest,
    DataProductPredecessorPage,
    DataProductResponse,
    DataProductUpdate,
    DataProductUseCaseLinkRequest,
)
from app.data_products.status import DataProductStatus
from app.tags.filtering import TagFilters
from app.use_cases.model import UseCase
from app.use_cases.schemas import UseCaseResponse
from app.users.model import User

router = APIRouter()


@router.get("/data-products/{product_id}/reviews", response_model=ProductReviewPage)
def product_reviews(
    product_id: int,
    db: DatabaseSession,
    current_user: Annotated[User, Depends(get_current_user)],
    review_id: Annotated[int | None, Query(gt=0)] = None,
    offset: Annotated[int, Query(ge=0)] = 0,
    limit: Annotated[int, Query(ge=1, le=50)] = 10,
    summary_only: bool = False,
    submitted_revision: datetime | None = None,
    published_version: Annotated[str | None, Query(max_length=64)] = None,
) -> ProductReviewPage:
    # Review evidence may include internal catalogue metadata, so this is a signed-in Product read.
    product = readable_product(product_id, db, current_user)
    return read_reviews(
        db,
        product,
        offset=offset,
        limit=limit,
        review_id=review_id,
        summary_only=summary_only,
        actor=current_user,
        submitted_revision=submitted_revision,
        published_version=published_version,
    )


@router.post(
    "/data-products/{product_id}/reviews/{review_id}/retry",
    status_code=status.HTTP_204_NO_CONTENT,
)
def retry_product_review(
    product_id: int,
    review_id: int,
    db: DatabaseSession,
    current_user: Annotated[User, Depends(get_current_user)],
) -> Response:
    # The worker takes over only after a successful authorized queue transition.
    retry_review(db, product_id, review_id, current_user)
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.get(
    "/data-products/{product_id}/explorer",
    response_model=ExplorerGraph,
    summary="Explore one exact Data Product catalogue entry",
    description="Uses the shared Data Explorer graph contract and traversal, preserving declared asset scope, explicit semantic mappings and registered Use Cases.",
)
def product_explorer(
    product_id: int,
    db: DatabaseSession,
    current_user: Annotated[User, Depends(get_current_user)],
) -> ExplorerGraph:
    # The selected catalogue identity, rather than its latest family sibling, anchors this graph.
    return read_product_explorer(db, current_user, product_id)


@router.get(
    "/data-products/{product_id}/use-cases", response_model=list[UseCaseResponse]
)
def list_data_product_use_cases(
    product_id: int,
    db: DatabaseSession,
    current_user: Annotated[User, Depends(get_current_user)],
) -> list[UseCase]:
    return service.list_use_cases(product_id, db)


@router.post(
    "/data-products/{product_id}/use-cases",
    response_model=UseCaseResponse,
    status_code=status.HTTP_201_CREATED,
)
def link_data_product_use_case(
    product_id: int,
    data: DataProductUseCaseLinkRequest,
    response: Response,
    db: DatabaseSession,
    current_user: Annotated[User, Depends(get_current_user)],
) -> UseCase:
    use_case, created = service.link_use_case(
        product_id, data.use_case_id, db, current_user
    )
    if not created:
        response.status_code = status.HTTP_200_OK
    return use_case


@router.delete(
    "/data-products/{product_id}/use-cases/{use_case_id}",
    status_code=status.HTTP_204_NO_CONTENT,
)
def unlink_data_product_use_case(
    product_id: int,
    use_case_id: int,
    db: DatabaseSession,
    current_user: Annotated[User, Depends(get_current_user)],
) -> Response:
    service.unlink_use_case(product_id, use_case_id, db, current_user)
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.post(
    "/data-products",
    response_model=DataProductResponse,
    status_code=status.HTTP_201_CREATED,
)
def create_data_product(
    data: DataProductApiCreate,
    db: DatabaseSession,
    current_user: Annotated[User, Depends(get_current_user)],
) -> DataProduct:
    # The programmatic contract has no status selector; proposals are distinct from publication.
    command = DataProductCreate.model_validate(
        {
            **data.model_dump(exclude_unset=True),
            "status": "build" if data.predecessor_id is not None else "published",
        }
    )
    return service.create_data_product(command, db, current_user, channel="api")


@router.post(
    "/data-products/ui-creations",
    response_model=DataProductResponse,
    status_code=status.HTTP_201_CREATED,
)
def create_ui_data_product(
    data: DataProductCreate,
    db: DatabaseSession,
    current_user: Annotated[User, Depends(get_current_user)],
) -> DataProduct:
    # A dedicated human UI adapter supplies provenance; request bodies cannot assign a creation method.
    return service.create_data_product(data, db, current_user, channel="steward_ui")


@router.post(
    "/data-products/suggest-definition",
    response_model=DataProductDefinitionSuggestionResponse,
)
def suggest_data_product_definition(
    data: DataProductDefinitionSuggestionRequest,
    db: DatabaseSession,
    current_user: Annotated[User, Depends(get_current_user)],
) -> DataProductDefinitionSuggestionResponse:
    # Generate a draft for the editor without creating or changing a Product.
    return suggest_definition(db, data, current_user)


@router.get(
    "/data-products/predecessor-choices", response_model=DataProductPredecessorPage
)
def predecessor_choices(
    db: DatabaseSession,
    current_user: Annotated[User, Depends(get_current_user)],
    search: Annotated[str, Query(max_length=255)] = "",
    offset: Annotated[int, Query(ge=0)] = 0,
    limit: Annotated[int, Query(ge=1, le=50)] = 20,
) -> DataProductPredecessorPage:
    # Only authorized eligible predecessors enter the searchable, paginated creation picker.
    return successor_service.list_predecessors(
        db, current_user, search=search, offset=offset, limit=limit
    )


@router.get(
    "/data-products/available-assets",
    response_model=AvailableDataProductAssetPageResponse,
)
def list_independent_data_product_assets(
    db: DatabaseSession,
    current_user: Annotated[User, Depends(get_current_user)],
    domain_id: Annotated[int | None, Query(gt=0)] = None,
    search: Annotated[str, Query(max_length=255)] = "",
    asset_type_id: Annotated[int | None, Query(gt=0)] = None,
    source_system_id: Annotated[int | None, Query(gt=0)] = None,
    asset_status: Annotated[AssetStatus | None, Query(alias="status")] = None,
    include_sources: bool = False,
    available_only: bool = False,
    data_format: DataFormat | None = None,
    offset: Annotated[int, Query(ge=0)] = 0,
    limit: Annotated[int, Query(ge=1, le=100)] = 25,
) -> AvailableDataProductAssetPageResponse:
    # A new independent family can select only unclaimed catalogue assets before creation.
    return service.list_available_assets(
        None,
        db,
        domain_id=domain_id,
        search=search,
        asset_type_id=asset_type_id,
        source_system_id=source_system_id,
        status=asset_status,
        include_sources=include_sources,
        available_only=available_only,
        data_format=data_format,
        offset=offset,
        limit=limit,
    )


@router.get("/data-products", response_model=list[DataProductResponse])
def list_data_products(
    db: DatabaseSession,
    current_user: Annotated[User, Depends(get_current_user)],
    tag_filter: TagFilters,
    offset: Annotated[int, Query(ge=0)] = 0,
    limit: Annotated[int, Query(ge=1, le=1000)] = 100,
) -> list[DataProduct]:
    return service.list_data_products(
        db, current_user, offset, limit, tag_filter=tag_filter
    )


@router.get("/data-products/discovery", response_model=DataProductDiscoveryPage)
def discover_products(
    request: Request,
    db: DatabaseSession,
    current_user: Annotated[User, Depends(get_current_user)],
    tag_filter: TagFilters,
    search: Annotated[str, Query(max_length=255)] = "",
    name_definition_only: bool = False,
    sort: DataProductSort = "name-asc",
    offset: Annotated[int, Query(ge=0)] = 0,
    limit: Annotated[int, Query(ge=1, le=100)] = 20,
    domain_ids: Annotated[list[int] | None, Query(max_length=100)] = None,
    statuses: Annotated[list[DataProductStatus] | None, Query(max_length=6)] = None,
    data_format: DataFormat | None = None,
    for_consumption: bool = False,
    types: Annotated[
        list[Literal["source-system aligned", "subject-oriented", "use case-specific"]]
        | None,
        Query(max_length=3),
    ] = None,
    certifications: Annotated[list[bool] | None, Query(max_length=2)] = None,
    quality_statuses: Annotated[
        list[DataProductQualityStatus] | None, Query(max_length=4)
    ] = None,
    mine: bool = False,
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
) -> DataProductDiscoveryPage:
    # Browse one page while keeping authentication and catalogue visibility unchanged.
    if domain_ids and any(identifier <= 0 for identifier in domain_ids):
        raise HTTPException(status_code=422, detail="Domain IDs must be positive")
    return discover_data_products(
        db,
        search=search,
        name_definition_only=name_definition_only,
        sort=sort,
        offset=offset,
        limit=limit,
        domain_ids=domain_ids,
        statuses=statuses,
        data_format=data_format,
        for_consumption=for_consumption,
        types=types,
        certifications=certifications,
        quality_statuses=quality_statuses,
        include_quality=request_allows_experience(
            request, ContributionGroup.QUALITY_REMEDIATION
        ),
        owner_id=current_user.id if mine else None,
        tag_filter=tag_filter,
        publication_methods=publication_methods,
        classifications=classifications,
        version_scope=version_scope,
        grouped=grouped,
        actor=current_user,
    )


@router.get(
    "/data-products/ownership-tasks/me", response_model=DataProductOwnershipTaskPage
)
def list_ownership_tasks(
    db: DatabaseSession,
    current_user: Annotated[User, Depends(get_current_user)],
    offset: Annotated[int, Query(ge=0)] = 0,
    limit: Annotated[int, Query(ge=1, le=100)] = 5,
    task_status: Annotated[
        Literal["open", "completed"], Query(alias="status")
    ] = "open",
) -> DataProductOwnershipTaskPage:
    # Keep the queue personal even when the signed-in user is an administrator.
    return service.list_ownership_tasks(db, current_user, offset, limit, task_status)


@router.get(
    "/data-products/ownership-tasks/me/summary",
    response_model=DataProductOwnershipTaskSummary,
)
def summarize_ownership_tasks(
    db: DatabaseSession,
    current_user: Annotated[User, Depends(get_current_user)],
) -> DataProductOwnershipTaskSummary:
    return service.summarize_ownership_tasks(db, current_user)


@router.post(
    "/data-products/{product_id}/acknowledge-ownership",
    response_model=DataProductResponse,
)
def acknowledge_ownership(
    product_id: int,
    data: DataProductOwnershipAcknowledgement,
    db: DatabaseSession,
    current_user: Annotated[User, Depends(get_current_user)],
) -> DataProduct:
    # Accept only the ownership currently assigned to this signed-in person.
    return service.acknowledge_ownership(product_id, data, db, current_user)


@router.get("/data-products/{product_id}", response_model=DataProductDetailResponse)
def read_data_product(
    product_id: int,
    db: DatabaseSession,
    current_user: Annotated[User, Depends(get_current_user)],
) -> DataProductDetailResponse:
    # Resolve advisory evidence only on the detail read, after the existing Product access path.
    product = service.read_data_product(product_id, db, current_user)
    score = read_current_review_score(db, product.id, product.last_updated)
    return DataProductDetailResponse(
        **DataProductResponse.model_validate(product).model_dump(),
        review_score=score,
    )


@router.put("/data-products/{product_id}", response_model=DataProductResponse)
def update_data_product(
    product_id: int,
    data: DataProductApiUpdate,
    db: DatabaseSession,
    current_user: Annotated[User, Depends(get_current_user)],
) -> DataProduct:
    # Integration edits preserve the locked lifecycle while the human adapter retains working-state controls.
    return service.update_data_product(
        product_id,
        DataProductUpdate.model_validate(data.model_dump(exclude_unset=True)),
        db,
        current_user,
    )


@router.put(
    "/data-products/{product_id}/ui-updates", response_model=DataProductResponse
)
def update_ui_data_product(
    product_id: int,
    data: DataProductUpdate,
    db: DatabaseSession,
    current_user: Annotated[User, Depends(get_current_user)],
    if_match: IfMatch = None,
) -> DataProduct:
    # Human authoring retains supported Draft/lifecycle actions without widening machine contracts.
    return service.update_data_product(
        product_id, data, db, current_user, expected_revision=if_match or ""
    )


@router.post(
    "/data-products/{product_id}/ownership-proposals",
    response_model=DataProductResponse,
)
def propose_product_owner(
    product_id: int,
    data: DataProductOwnerTransferRequest,
    db: DatabaseSession,
    current_user: Annotated[User, Depends(get_current_user)],
) -> DataProduct:
    # Reuse the same locked and administrator-authorized proposal path as the editor.
    return service.propose_owner_transfer(
        product_id, data.data_product_owner_id, db, current_user
    )


@router.delete("/data-products/{product_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_data_product(
    product_id: int,
    db: DatabaseSession,
    current_user: Annotated[User, Depends(get_current_user)],
) -> Response:
    service.delete_data_product(product_id, db, current_user)
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.post(
    "/data-products/{product_id}/assets",
    response_model=DataProductAssetResponse,
    status_code=status.HTTP_201_CREATED,
)
def link_data_product_asset(
    product_id: int,
    data: DataProductAssetLinkRequest,
    response: Response,
    db: DatabaseSession,
    current_user: Annotated[User, Depends(get_current_user)],
) -> DataProductAssetResponse:
    result, created = service.link_asset(product_id, data.asset_id, db, current_user)
    if not created:
        response.status_code = status.HTTP_200_OK
    return result


@router.delete(
    "/data-products/{product_id}/assets/{asset_id}",
    status_code=status.HTTP_204_NO_CONTENT,
)
def unlink_data_product_asset(
    product_id: int,
    asset_id: int,
    db: DatabaseSession,
    current_user: Annotated[User, Depends(get_current_user)],
) -> Response:
    service.unlink_asset(product_id, asset_id, db, current_user)
    return Response(status_code=status.HTTP_204_NO_CONTENT)


def _business_term_link_etag(
    link: DataProductBusinessTermResponse, response: Response
) -> DataProductBusinessTermResponse:
    response.headers["ETag"] = f'"{link.row_version}"'
    return link


@router.get(
    "/data-products/{product_id}/available-business-terms",
    response_model=list[BusinessTermResponse],
)
def available_data_product_business_terms(
    product_id: int,
    db: DatabaseSession,
    current_user: Annotated[User, Depends(get_current_user)],
    offset: Annotated[int, Query(ge=0)] = 0,
    limit: Annotated[int, Query(ge=1, le=100)] = 100,
) -> list[BusinessTerm]:
    # The Product decides the eligible domain; callers cannot override it.
    return service.available_business_terms(
        product_id, db, current_user, offset=offset, limit=limit
    )


@router.get(
    "/data-products/{product_id}/business-terms",
    response_model=list[DataProductBusinessTermResponse],
)
def list_data_product_business_terms(
    product_id: int,
    db: DatabaseSession,
    current_user: Annotated[User, Depends(get_current_user)],
    include_retired: bool = False,
) -> list[DataProductBusinessTermResponse]:
    return service.list_business_term_links(
        product_id, db, current_user, include_retired=include_retired
    )


@router.post(
    "/data-products/{product_id}/business-terms",
    response_model=DataProductBusinessTermResponse,
    status_code=status.HTTP_201_CREATED,
)
def link_data_product_business_term(
    product_id: int,
    data: DataProductBusinessTermLinkRequest,
    response: Response,
    db: DatabaseSession,
    current_user: Annotated[User, Depends(get_current_user)],
) -> DataProductBusinessTermResponse:
    link, created = service.link_business_term(
        product_id, data.business_term_id, db, current_user
    )
    if not created:
        response.status_code = status.HTTP_200_OK
    return _business_term_link_etag(link, response)


@router.delete(
    "/data-products/{product_id}/business-terms/{term_id}",
    status_code=status.HTTP_204_NO_CONTENT,
)
def unlink_data_product_business_term(
    product_id: int,
    term_id: int,
    db: DatabaseSession,
    current_user: Annotated[User, Depends(get_current_user)],
    if_match: IfMatch = None,
) -> Response:
    service.unlink_business_term(
        product_id,
        term_id,
        db,
        current_user,
        business_term_service.parse_if_match(if_match),
    )
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.post(
    "/data-products/{product_id}/business-terms/{term_id}/restore",
    response_model=DataProductBusinessTermResponse,
)
def restore_data_product_business_term(
    product_id: int,
    term_id: int,
    response: Response,
    db: DatabaseSession,
    current_user: Annotated[User, Depends(get_current_user)],
    if_match: IfMatch = None,
) -> DataProductBusinessTermResponse:
    link = service.restore_business_term_link(
        product_id,
        term_id,
        db,
        current_user,
        business_term_service.parse_if_match(if_match),
    )
    return _business_term_link_etag(link, response)


@router.get(
    "/data-products/{product_id}/assets",
    response_model=DataProductAssetPageResponse,
)
def list_data_product_assets(
    product_id: int,
    db: DatabaseSession,
    current_user: Annotated[User, Depends(get_current_user)],
    search: Annotated[str, Query(max_length=255)] = "",
    asset_type_id: Annotated[int | None, Query(gt=0)] = None,
    source_system_id: Annotated[int | None, Query(gt=0)] = None,
    asset_status: Annotated[AssetStatus | None, Query(alias="status")] = None,
    offset: Annotated[int, Query(ge=0)] = 0,
    limit: Annotated[int, Query(ge=1, le=100)] = 25,
) -> DataProductAssetPageResponse:
    return service.list_linked_assets(
        product_id,
        db,
        search=search,
        asset_type_id=asset_type_id,
        source_system_id=source_system_id,
        status=asset_status,
        offset=offset,
        limit=limit,
    )


@router.get(
    "/data-products/{product_id}/available-assets",
    response_model=AvailableDataProductAssetPageResponse,
)
def list_available_data_product_assets(
    product_id: int,
    db: DatabaseSession,
    current_user: Annotated[User, Depends(get_current_user)],
    search: Annotated[str, Query(max_length=255)] = "",
    asset_type_id: Annotated[int | None, Query(gt=0)] = None,
    source_system_id: Annotated[int | None, Query(gt=0)] = None,
    asset_status: Annotated[AssetStatus | None, Query(alias="status")] = None,
    include_sources: bool = False,
    available_only: bool = False,
    data_format: DataFormat | None = None,
    offset: Annotated[int, Query(ge=0)] = 0,
    limit: Annotated[int, Query(ge=1, le=100)] = 25,
) -> AvailableDataProductAssetPageResponse:
    return service.list_available_assets(
        product_id,
        db,
        search=search,
        asset_type_id=asset_type_id,
        source_system_id=source_system_id,
        status=asset_status,
        include_sources=include_sources,
        available_only=available_only,
        data_format=data_format,
        offset=offset,
        limit=limit,
    )
