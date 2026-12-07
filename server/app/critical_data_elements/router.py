"""Authenticated CDE endpoints using Marketplace's shared /api alias and ETags."""

from typing import Annotated

from fastapi import APIRouter, Path, Query, Response

from app.business_terms.service import parse_if_match
from app.core.dependencies import CurrentUser, DatabaseSession, IfMatch
from app.core.http_errors import HttpErrorResponse
from app.critical_data_elements import service
from app.critical_data_elements.model import CriticalDataElement
from app.critical_data_elements.schemas import (
    CatalogueSummary,
    CDECreate,
    CDEFilters,
    CDEOptions,
    CDEPage,
    CDEPatch,
    CDEPermissions,
    CDEResponse,
    CDEStatistics,
)

router = APIRouter(
    tags=["Critical Data Elements"],
    responses={
        code: {"model": HttpErrorResponse} for code in (403, 404, 409, 412, 428)
    },
)
Identity = Annotated[int, Path(gt=0, le=2147483647)]
Offset = Annotated[int, Query(ge=0)]
Limit = Annotated[int, Query(ge=1, le=100)]


def with_etag(row: CriticalDataElement, response: Response) -> CriticalDataElement:
    # Every readable/mutated designation supplies the token needed for the next operation.
    response.headers["ETag"] = f'"{row.row_version}"'
    return row


@router.get("/critical-data-elements", response_model=CDEPage)
def list_cdes(
    db: DatabaseSession, actor: CurrentUser, filters: Annotated[CDEFilters, Query()]
) -> CDEPage:
    # A single query model exposes flat filter/pagination parameters in OpenAPI.
    return service.list_cdes(db, actor, filters, filters.offset, filters.limit)


@router.post("/critical-data-elements", response_model=CDEResponse, status_code=201)
def create_cde(
    data: CDECreate, db: DatabaseSession, actor: CurrentUser, response: Response
) -> CriticalDataElement:
    # Caller-supplied status, creator and approval metadata are rejected by the schema.
    return with_etag(service.create(db, actor, data), response)


@router.get("/critical-data-elements/statistics", response_model=CDEStatistics)
def cde_statistics(db: DatabaseSession, actor: CurrentUser):
    # Totals describe the readable catalogue rather than a downloaded result page.
    return service.statistics(db, actor)


@router.get("/critical-data-elements/options", response_model=CDEOptions)
def cde_options(db: DatabaseSession, actor: CurrentUser):
    # Scope creation options expose only existing effective governance authority.
    return service.options(db, actor)


@router.get(
    "/critical-data-elements/{identity}/permissions", response_model=CDEPermissions
)
def cde_permissions(identity: Identity, db: DatabaseSession, actor: CurrentUser):
    # The browser renders actions from server decisions and mutations check them again.
    return service.permissions(db, actor, identity)


@router.get(
    "/critical-data-elements/{identity}/assets", response_model=list[CatalogueSummary]
)
def cde_assets(
    identity: Identity,
    db: DatabaseSession,
    actor: CurrentUser,
    offset: Offset = 0,
    limit: Limit = 25,
):
    # Read-only indirect relationships follow published Products without propagating criticality.
    return service.related_physical_assets(db, actor, identity, offset, limit)


@router.get("/critical-data-elements/{identity}", response_model=CDEResponse)
def read_cde(
    identity: Identity, db: DatabaseSession, actor: CurrentUser, response: Response
) -> CriticalDataElement:
    # Private glossary rules cover direct CDE URLs as well as listings.
    return with_etag(service.read(db, actor, identity), response)


@router.patch("/critical-data-elements/{identity}", response_model=CDEResponse)
def update_cde(
    identity: Identity,
    data: CDEPatch,
    db: DatabaseSession,
    actor: CurrentUser,
    response: Response,
    if_match: IfMatch = None,
) -> CriticalDataElement:
    # Optimistic concurrency follows existing If-Match 428/412 semantics.
    return with_etag(
        service.update(db, actor, identity, data, parse_if_match(if_match)), response
    )


@router.post("/critical-data-elements/{identity}/approve", response_model=CDEResponse)
def approve_cde(
    identity: Identity,
    db: DatabaseSession,
    actor: CurrentUser,
    response: Response,
    if_match: IfMatch = None,
) -> CriticalDataElement:
    # Publication-level domain authority or enterprise administration approves a proposal.
    return with_etag(
        service.transition(db, actor, identity, "approve", parse_if_match(if_match)),
        response,
    )


@router.post("/critical-data-elements/{identity}/retire", response_model=CDEResponse)
def retire_cde(
    identity: Identity,
    db: DatabaseSession,
    actor: CurrentUser,
    response: Response,
    if_match: IfMatch = None,
) -> CriticalDataElement:
    # Retirement preserves the identity, scope uniqueness and decision attribution.
    return with_etag(
        service.transition(db, actor, identity, "retire", parse_if_match(if_match)),
        response,
    )


@router.post(
    "/critical-data-elements/{identity}/reactivate", response_model=CDEResponse
)
def reactivate_cde(
    identity: Identity,
    db: DatabaseSession,
    actor: CurrentUser,
    response: Response,
    if_match: IfMatch = None,
) -> CriticalDataElement:
    # Reopening clears the prior approval and requires a fresh approval operation.
    return with_etag(
        service.transition(db, actor, identity, "reactivate", parse_if_match(if_match)),
        response,
    )


@router.get("/business-terms/{term_id}/critical-data-elements", response_model=CDEPage)
def term_cdes(
    term_id: Identity,
    db: DatabaseSession,
    actor: CurrentUser,
    offset: Offset = 0,
    limit: Limit = 25,
) -> CDEPage:
    # Traverse the existing stable Business Term identity without copying its attributes.
    service.readable_term(db, actor, term_id)
    return service.list_cdes(
        db, actor, CDEFilters(business_term_id=term_id), offset, limit
    )
