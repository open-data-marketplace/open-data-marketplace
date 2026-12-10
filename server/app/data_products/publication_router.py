"""Programmatic operations deliberately support both Users and independent Agents."""

from typing import Annotated

from fastapi import APIRouter, Header, Path, Query, Response, status

from app.authorization.authentication import CurrentPrincipal
from app.core.dependencies import CurrentUser, DatabaseSession
from app.data_products import application_service, detail_service
from app.data_products import publication_service as service
from app.data_products.application_schemas import (
    ApplicationCreateRequest,
    ApplicationProductDetail,
    ApplicationProductPage,
    ApplicationProductResult,
    ApplicationUpdateRequest,
    ApplicationValidationRequest,
)
from app.data_products.compatibility_schemas import ProductCompatibilityResponse
from app.data_products.compatibility_service import read_compatibility
from app.data_products.detail_schemas import (
    ProductAssetMemberships,
    ProductPublicationDetail,
    PublicationReleaseSummaryPage,
    ReleaseYamlResponse,
)
from app.data_products.publication_schemas import (
    DriftResponse,
    PublicationRequest,
    PublicationValidation,
    PublishRequest,
    ReleasePage,
    ReleaseResponse,
    UiPublicationRequest,
)
from app.data_products.schemas import DataProductResponse
from app.external_applications.authentication import (
    CurrentApplicationPublicationPrincipal,
    CurrentPublicationPrincipal,
)

router = APIRouter()


@router.get(
    "/data-products/{product_id}/compatibility",
    response_model=ProductCompatibilityResponse,
)
def read_product_compatibility(
    product_id: Annotated[int, Path(gt=0)], db: DatabaseSession, actor: CurrentPrincipal
) -> ProductCompatibilityResponse:
    # Current scan health is readable separately from immutable publication checks.
    return read_compatibility(product_id, db, actor)


@router.get("/application/data-products", response_model=ApplicationProductPage)
def list_application_products(
    db: DatabaseSession,
    actor: CurrentApplicationPublicationPrincipal,
    response: Response,
    offset: Annotated[int, Query(ge=0)] = 0,
    limit: Annotated[int, Query(ge=1, le=100)] = 50,
    search: Annotated[
        str,
        Query(
            max_length=255,
            description="Literal case- and accent-insensitive search in published Product names and descriptions.",
        ),
    ] = "",
) -> ApplicationProductPage:
    # Discovery stays within the token's Data Domain and excludes Asset payloads.
    response.headers["Cache-Control"] = "no-store"
    return application_service.list_products(
        db, actor, offset=offset, limit=limit, search=search
    )


@router.get(
    "/application/data-products/{product_id}", response_model=ApplicationProductDetail
)
def read_application_product(
    product_id: Annotated[int, Path(gt=0)],
    db: DatabaseSession,
    actor: CurrentApplicationPublicationPrincipal,
) -> ApplicationProductDetail:
    # Detail includes only explicit, same-domain Product memberships.
    return application_service.read_product(product_id, db, actor)


@router.post(
    "/application/data-products",
    response_model=ApplicationProductResult,
    status_code=status.HTTP_202_ACCEPTED,
    responses={
        200: {
            "model": ApplicationProductResult,
            "description": "Existing creation receipt",
        }
    },
)
def create_application_product(
    data: ApplicationCreateRequest,
    response: Response,
    db: DatabaseSession,
    actor: CurrentApplicationPublicationPrincipal,
    idempotency_key: Annotated[
        str, Header(alias="Idempotency-Key", min_length=1, max_length=128)
    ],
) -> ApplicationProductResult:
    # A new application-owned request nominates a human; 202 never claims that an unapproved draft is published.
    result = application_service.create_product(data, idempotency_key, db, actor)
    if result.outcome == "existing":
        response.status_code = status.HTTP_200_OK
    return result


@router.post(
    "/application/data-products/{product_id}/validate",
    response_model=PublicationValidation,
)
def validate_application_product(
    product_id: Annotated[int, Path(gt=0)],
    data: ApplicationValidationRequest,
    db: DatabaseSession,
    actor: CurrentApplicationPublicationPrincipal,
) -> PublicationValidation:
    # Path-based previews resolve the same server-managed family identity as publication.
    return application_service.validate_update(product_id, data, db, actor)


@router.put(
    "/application/data-products/{product_id}",
    response_model=ApplicationProductResult,
    responses={
        202: {
            "model": ApplicationProductResult,
            "description": "Major awaiting UI ownership acknowledgement",
        }
    },
)
def update_application_product(
    product_id: Annotated[int, Path(gt=0)],
    data: ApplicationUpdateRequest,
    response: Response,
    db: DatabaseSession,
    actor: CurrentApplicationPublicationPrincipal,
) -> ApplicationProductResult:
    # Patch/minor publication and explicit next-major successors share the returned Product identity contract.
    result = application_service.update_product(product_id, data, db, actor)
    if result.outcome == "ownership_pending":
        response.status_code = status.HTTP_202_ACCEPTED
    return result


@router.get(
    "/data-products/{product_id}/release-summaries",
    response_model=PublicationReleaseSummaryPage,
)
def read_release_summaries(
    product_id: int,
    db: DatabaseSession,
    actor: CurrentPrincipal,
    offset: Annotated[int, Query(ge=0)] = 0,
    limit: Annotated[int, Query(ge=1, le=50)] = 20,
) -> PublicationReleaseSummaryPage:
    # Dropdowns and history tables fetch compact metadata; only the selected release loads its YAML.
    return detail_service.list_release_summaries(
        product_id, db, actor, offset=offset, limit=limit
    )


@router.get(
    "/data-products/{product_id}/publication-detail",
    response_model=ProductPublicationDetail,
)
def read_publication_detail(
    product_id: int, db: DatabaseSession, actor: CurrentPrincipal
) -> ProductPublicationDetail:
    # Creation identity and authorized major navigation are distinct from release evidence.
    return detail_service.publication_detail(product_id, db, actor)


@router.get(
    "/data-products/{product_id}/asset-memberships",
    response_model=ProductAssetMemberships,
)
def read_asset_memberships(
    product_id: int, db: DatabaseSession, actor: CurrentPrincipal
) -> ProductAssetMemberships:
    # Return readable sibling memberships without granting live Asset access.
    return detail_service.asset_memberships(product_id, db, actor)


@router.get(
    "/data-products/{product_id}/releases/{version}/yaml",
    response_model=ReleaseYamlResponse,
)
def read_release_yaml(
    product_id: int,
    version: str,
    db: DatabaseSession,
    actor: CurrentPublicationPrincipal,
) -> ReleaseYamlResponse:
    # Copy and download clients receive the same immutable text displayed in the viewer.
    return detail_service.release_yaml(product_id, version, db, actor)


@router.post(
    "/data-products/{product_id}/ui-major-proposals",
    response_model=DataProductResponse,
    status_code=status.HTTP_201_CREATED,
)
def create_ui_major_proposal(
    product_id: int, data: UiPublicationRequest, db: DatabaseSession, actor: CurrentUser
) -> DataProductResponse:
    # Staging creates a new ownership decision, not a published copy of its predecessor.
    return service.create_ui_major_proposal(product_id, data, db, actor)


@router.post(
    "/data-products/{product_id}/ui-publications/validate",
    response_model=PublicationValidation,
)
def validate_ui_publication(
    product_id: int, data: UiPublicationRequest, db: DatabaseSession, actor: CurrentUser
) -> PublicationValidation:
    return service.validate_ui_publication(product_id, data, db, actor)


@router.post(
    "/data-products/{product_id}/ui-publications",
    response_model=ReleaseResponse,
    status_code=status.HTTP_201_CREATED,
)
def publish_ui(
    product_id: int, data: UiPublicationRequest, db: DatabaseSession, actor: CurrentUser
) -> ReleaseResponse:
    return service.publish_ui(product_id, data, db, actor)


@router.post(
    "/data-product-publication-drafts",
    response_model=DataProductResponse,
    status_code=status.HTTP_201_CREATED,
)
def create_draft(
    data: PublishRequest, db: DatabaseSession, actor: CurrentPublicationPrincipal
) -> DataProductResponse:
    return service.create_draft(data, db, actor)


@router.post(
    "/data-product-publications/validate", response_model=PublicationValidation
)
def validate_publication(
    data: PublicationRequest, db: DatabaseSession, actor: CurrentPublicationPrincipal
) -> PublicationValidation:
    return service.validate_publication(data, db, actor)


@router.post(
    "/data-product-publications",
    response_model=ReleaseResponse,
    status_code=status.HTTP_201_CREATED,
)
def publish(
    data: PublishRequest, db: DatabaseSession, actor: CurrentPublicationPrincipal
) -> ReleaseResponse:
    return service.publish(data, db, actor, channel="api")


@router.get("/data-products/{product_id}/releases", response_model=ReleasePage)
def list_releases(
    product_id: int,
    db: DatabaseSession,
    actor: CurrentPublicationPrincipal,
    offset: Annotated[int, Query(ge=0)] = 0,
    limit: Annotated[int, Query(ge=1, le=50)] = 20,
) -> ReleasePage:
    return service.list_releases(product_id, db, actor, offset=offset, limit=limit)


@router.get(
    "/data-products/{product_id}/releases/{version}", response_model=ReleaseResponse
)
def read_release(
    product_id: int,
    version: str,
    db: DatabaseSession,
    actor: CurrentPublicationPrincipal,
) -> ReleaseResponse:
    return ReleaseResponse.model_validate(
        service.read_release(product_id, version, db, actor)
    )


@router.get(
    "/data-products/{product_id}/releases/{version}/drift", response_model=DriftResponse
)
def read_drift(
    product_id: int, version: str, db: DatabaseSession, actor: CurrentPrincipal
) -> DriftResponse:
    return service.drift(product_id, version, db, actor)
