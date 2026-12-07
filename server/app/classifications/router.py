"""Authenticated confidentiality reference, assignment, resolution and preview endpoints."""

from typing import Annotated

from fastapi import APIRouter, Path, Query, Response
from sqlalchemy import select

from app.business_terms.service import parse_if_match
from app.classifications.definitions import ClassificationTargetType as Kind
from app.classifications.discovery import ClassificationDiscoveryPage
from app.classifications.model import Classification, ClassificationAssignment
from app.classifications.schemas import (
    AssignmentCreate,
    AssignmentPatch,
    AssignmentResponse,
    BatchRequest,
    ClassificationAssignmentPage,
    ClassificationDiscoveryFilters,
    ClassificationPropagationSummary,
    ClassificationResponse,
    ClassificationStatistic,
    EffectiveClassification,
    ImpactRequest,
    ImpactResponse,
    TargetReference,
)
from app.classifications.service import ClassificationService
from app.core.dependencies import CurrentUser, DatabaseSession, IfMatch
from app.core.http_errors import HttpErrorResponse

router = APIRouter(
    tags=["Classifications"],
    responses={
        code: {"model": HttpErrorResponse} for code in (403, 404, 409, 412, 413, 428)
    },
)
Identity = Annotated[int, Path(gt=0, le=9223372036854775807)]


def with_etag(
    row: ClassificationAssignment, response: Response
) -> ClassificationAssignment:
    # Assignment readers receive a stable concurrency token for the next edit or removal.
    response.headers["ETag"] = f'"{row.row_version}"'
    return row


@router.get("/classifications", response_model=list[ClassificationResponse])
def classifications(db: DatabaseSession, actor: CurrentUser):
    # The reference catalogue is shared by enabled readers and has no mutation endpoints.
    ClassificationService(db, actor)
    return list(db.scalars(select(Classification).order_by(Classification.rank)))


@router.get("/classification-assignments", response_model=ClassificationAssignmentPage)
def assignments(
    db: DatabaseSession,
    actor: CurrentUser,
    target_type: Kind | None = None,
    target_id: Annotated[int | None, Query(gt=0, le=9223372036854775807)] = None,
    classification_id: Annotated[int | None, Query(gt=0, le=2147483647)] = None,
    offset: Annotated[int, Query(ge=0)] = 0,
    limit: Annotated[int, Query(ge=1, le=100)] = 25,
):
    # Filters and pagination remain server-side, including inaccessible CDE exclusions.
    return ClassificationService(db, actor).list_assignments(
        target_type, target_id, classification_id, offset, limit
    )


@router.post(
    "/classification-assignments", response_model=AssignmentResponse, status_code=201
)
def assign(
    data: AssignmentCreate, db: DatabaseSession, actor: CurrentUser, response: Response
):
    # Every write delegates authorization to the checked service, including non-browser callers.
    return with_etag(
        ClassificationService(db, actor).assign_classification(data), response
    )


@router.patch(
    "/classification-assignments/{identity}", response_model=AssignmentResponse
)
def update(
    identity: Identity,
    data: AssignmentPatch,
    db: DatabaseSession,
    actor: CurrentUser,
    response: Response,
    if_match: IfMatch = None,
):
    # Existing precondition handling distinguishes missing, malformed and stale ETags.
    return with_etag(
        ClassificationService(db, actor).update_classification(
            identity, data, parse_if_match(if_match)
        ),
        response,
    )


@router.delete("/classification-assignments/{identity}", status_code=204)
def remove(
    identity: Identity,
    db: DatabaseSession,
    actor: CurrentUser,
    if_match: IfMatch = None,
) -> Response:
    # Only the reviewed direct assignment is removed, leaving all referenced entities intact.
    ClassificationService(db, actor).remove_classification(
        identity, parse_if_match(if_match)
    )
    return Response(status_code=204)


@router.get(
    "/classifications/effective/{target_type}/{target_id}",
    response_model=EffectiveClassification,
)
def effective(
    target_type: Kind, target_id: Identity, db: DatabaseSession, actor: CurrentUser
):
    # Path entity types are a closed vocabulary, never arbitrary table names.
    return ClassificationService(db, actor).get_effective_classification(
        TargetReference(target_type=target_type, target_id=target_id)
    )


@router.post(
    "/classifications/effective/batch", response_model=list[EffectiveClassification]
)
def batch(data: BatchRequest, db: DatabaseSession, actor: CurrentUser):
    # A bounded request shares graph queries and preserves caller ordering.
    return ClassificationService(db, actor).get_effective_classifications(data.targets)


@router.post("/classifications/impact-preview", response_model=ImpactResponse)
def preview(data: ImpactRequest, db: DatabaseSession, actor: CurrentUser):
    # This administrator-only endpoint never adds, updates or commits assignment records.
    return ClassificationService(db, actor).impact_preview(data)


@router.get(
    "/classifications/propagation/{target_type}/{target_id}",
    response_model=ClassificationPropagationSummary,
)
def propagation(
    target_type: Kind, target_id: Identity, db: DatabaseSession, actor: CurrentUser
):
    # Current reachability uses the same bounded five-rule graph as assignment previews.
    return ClassificationService(db, actor).propagation_summary(
        TargetReference(target_type=target_type, target_id=target_id)
    )


@router.get("/classifications/statistics", response_model=list[ClassificationStatistic])
def discovery_statistics(db: DatabaseSession, actor: CurrentUser):
    # Fixed definitions stay read-only while their visible effective counts are calculated dynamically.
    return ClassificationService(db, actor).discovery_statistics()


@router.get(
    "/classifications/{classification_code}/entities",
    response_model=ClassificationDiscoveryPage,
)
def discover_entities(
    classification_code: str,
    filters: Annotated[ClassificationDiscoveryFilters, Query()],
    db: DatabaseSession,
    actor: CurrentUser,
):
    # SQL performs all exact-level matching, visibility, filtering, facets and pagination.
    return ClassificationService(db, actor).discover(classification_code, filters)
