"""HTTP contracts for checked revision services; authority stays in business services."""

from typing import Annotated

from fastapi import APIRouter, Depends, Query, Response
from pydantic import JsonValue

from app.core.dependencies import CurrentUser, DatabaseSession
from app.data_use_contracts.owner_workflow import (
    ApprovalScope,
    BundleAmendmentRequest,
    ConsumerAmendmentRequest,
    OwnerAddendumRequest,
    OwnerWorkflow,
)
from app.data_use_contracts.revision_runtime import (
    RevisionRuntime,
    get_revision_runtime,
)
from app.data_use_contracts.revision_schemas import (
    DraftRevisionRequest,
    MaskingPolicyOption,
    PolicyValidationRequest,
    ProposedRevision,
    RevisionComparison,
    RevisionErrorResponse,
    RevisionPage,
    RevisionResponse,
    ValidationResult,
)
from app.data_use_contracts.revision_service import RevisionService

router = APIRouter(
    prefix="/data-use-contracts/{contract_id}",
    tags=["Data Use Contract revisions"],
    responses={
        code: {"model": RevisionErrorResponse}
        for code in (401, 403, 404, 409, 422, 503)
    },
)
Runtime = Annotated[RevisionRuntime, Depends(get_revision_runtime)]


@router.get("/revisions", response_model=RevisionPage)
def list_revisions(
    contract_id: int,
    db: DatabaseSession,
    actor: CurrentUser,
    offset: Annotated[int, Query(ge=0)] = 0,
    limit: Annotated[int, Query(ge=1, le=100)] = 25,
) -> RevisionPage:
    # Pagination describes permanent history without returning every ODCS document.
    return RevisionService(db, actor).list(contract_id, offset, limit)


@router.get(
    "/revisions/current",
    response_model=RevisionResponse,
)
def current_revision(
    contract_id: int,
    db: DatabaseSession,
    actor: CurrentUser,
    include_document: bool = False,
) -> RevisionResponse:
    # Current evidence does not imply owner approval or implemented access.
    return RevisionService(db, actor).pointer(contract_id, False, include_document)


@router.get(
    "/revisions/effective",
    response_model=RevisionResponse,
)
def effective_revision(
    contract_id: int,
    db: DatabaseSession,
    actor: CurrentUser,
    include_document: bool = False,
) -> RevisionResponse:
    # Missing approval is an explicit 404; there is no fallback to the latest draft.
    return RevisionService(db, actor).pointer(contract_id, True, include_document)


@router.get("/revisions/compare", response_model=RevisionComparison)
def compare_revisions(
    contract_id: int,
    db: DatabaseSession,
    actor: CurrentUser,
    from_revision_id: Annotated[int, Query(gt=0)],
    to_revision_id: Annotated[int, Query(gt=0)],
) -> RevisionComparison:
    # Both revision identities are checked against the route's contract before comparison.
    return RevisionService(db, actor).compare(
        contract_id, from_revision_id, to_revision_id
    )


@router.get(
    "/revisions/{revision_id}",
    response_model=RevisionResponse,
)
def read_revision(
    contract_id: int,
    revision_id: int,
    db: DatabaseSession,
    actor: CurrentUser,
    include_document: bool = False,
) -> RevisionResponse:
    # Document and policy bodies are opt-in so callers can choose metadata or the full snapshot.
    return RevisionService(db, actor).detail(contract_id, revision_id, include_document)


@router.get("/revisions/{revision_id}/odcs", response_model=dict[str, JsonValue])
def revision_odcs(
    contract_id: int,
    revision_id: int,
    db: DatabaseSession,
    actor: CurrentUser,
) -> dict[str, JsonValue]:
    # Return the complete standard document exactly as stored.
    return RevisionService(db, actor).document(contract_id, revision_id)


@router.get("/odcs", response_model=dict[str, JsonValue])
def current_odcs(
    contract_id: int, db: DatabaseSession, actor: CurrentUser
) -> dict[str, JsonValue]:
    # This convenience resource explicitly selects current evidence, without promoting it to effective.
    return RevisionService(db, actor).document(contract_id, None)


@router.post("/revisions/validate", response_model=ValidationResult)
def validate_revision(
    contract_id: int,
    data: ProposedRevision,
    db: DatabaseSession,
    actor: CurrentUser,
    runtime: Runtime,
) -> ValidationResult:
    # A validation request reads catalogue evidence and never persists a draft or approval.
    return RevisionService(db, actor, runtime).validate(contract_id, data)


@router.post("/access-policies/validate", response_model=ValidationResult)
def validate_policy(
    contract_id: int,
    data: PolicyValidationRequest,
    db: DatabaseSession,
    actor: CurrentUser,
    runtime: Runtime,
) -> ValidationResult:
    # Safe WHERE previews are generated only after predicate, membership and ownership checks.
    return RevisionService(db, actor, runtime).validate_policy(contract_id, data)


@router.post(
    "/revisions/drafts",
    response_model=RevisionResponse,
    status_code=201,
)
def create_draft(
    contract_id: int,
    data: DraftRevisionRequest,
    response: Response,
    db: DatabaseSession,
    actor: CurrentUser,
    runtime: Runtime,
) -> RevisionResponse:
    # Retry receipts return 200 while a newly appended immutable draft returns 201.
    result = RevisionService(db, actor, runtime).draft(contract_id, data)
    if not result.created:
        response.status_code = 200
    return result.revision


@router.get("/data-products/{product_id}/approval-scope", response_model=ApprovalScope)
def approval_scope(
    contract_id: int, product_id: int, db: DatabaseSession, actor: CurrentUser
) -> ApprovalScope:
    # Confirmation exposes the fingerprint of precisely the assigned Product projection.
    return OwnerWorkflow(db, actor).scope(contract_id, product_id)


@router.post(
    "/data-products/{product_id}/addendums",
    response_model=RevisionResponse,
    status_code=201,
)
def commit_addendum(
    contract_id: int,
    product_id: int,
    data: OwnerAddendumRequest,
    db: DatabaseSession,
    actor: CurrentUser,
    runtime: Runtime,
) -> RevisionResponse:
    # Business services enforce scope, validation, concurrency and atomic approval invalidation.
    return OwnerWorkflow(db, actor, runtime).addendum(contract_id, product_id, data)


@router.post(
    "/revisions/bundle-amendments", response_model=RevisionResponse, status_code=201
)
def amend_bundles(
    contract_id: int,
    data: BundleAmendmentRequest,
    db: DatabaseSession,
    actor: CurrentUser,
    runtime: Runtime,
) -> RevisionResponse:
    # The previous effective revision remains in force while the changed owners review the new request.
    return OwnerWorkflow(db, actor, runtime).amend_bundles(contract_id, data)


@router.post("/revisions/amendments", response_model=RevisionResponse, status_code=201)
def consumer_amendment(
    contract_id: int,
    data: ConsumerAmendmentRequest,
    db: DatabaseSession,
    actor: CurrentUser,
    runtime: Runtime,
) -> RevisionResponse:
    # Starting another review preserves the existing effective and implemented revisions.
    return OwnerWorkflow(db, actor, runtime).amendment(contract_id, data)


@router.get(
    "/access-policies/masking-catalog", response_model=list[MaskingPolicyOption]
)
def masking_catalog(
    contract_id: int, db: DatabaseSession, actor: CurrentUser, runtime: Runtime
) -> list[MaskingPolicyOption]:
    # The picker describes reviewed intent only; it does not assert that source access has been deployed.
    RevisionService(db, actor).authorization.contract(contract_id)
    return [
        MaskingPolicyOption(
            policy_id=identity[0],
            version=identity[1],
            output_type=definition.output_type,
            parameter_schema=definition.parameters.model_json_schema(),
        )
        for identity, definition in sorted(runtime.masks.items())
    ]
