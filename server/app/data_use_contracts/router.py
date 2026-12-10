import logging
from typing import Annotated
from uuid import UUID

import httpx2 as httpx
from fastapi import APIRouter, Header, HTTPException, Query, Response, status

from app.core.credentials import CredentialDecryptionError
from app.core.dependencies import CurrentUser, DatabaseSession
from app.data_use_contracts import access_request_service, deployment_state, service
from app.data_use_contracts.access_request_schemas import (
    AccessRequestDraftInput,
    AccessRequestResult,
    ConfirmAccessRequest,
)
from app.data_use_contracts.models import DataUseContract
from app.data_use_contracts.revision_router import router as revision_router
from app.data_use_contracts.revision_schemas import RevisionErrorResponse
from app.data_use_contracts.schemas import (
    DataUseContractAdminApproveRequest,
    DataUseContractApproveRequest,
    DataUseContractCompletedReviewPage,
    DataUseContractCreate,
    DataUseContractDeployedViews,
    DataUseContractDetailResponse,
    DataUseContractOverviewPage,
    DataUseContractOverviewQuery,
    DataUseContractPendingReviewPage,
    DataUseContractPendingReviewQuery,
    DataUseContractRejectRequest,
    DataUseContractRequest,
    DataUseContractResponse,
    DataUseContractReviewSummary,
    DataUseContractSummary,
    DataUseContractUpdate,
    RequestScopePreview,
)
from app.unity_catalog.views import read_deployed_views

router = APIRouter()
logger = logging.getLogger(__name__)


@router.get(
    "/data-use-contracts/{contract_id}/deployment/views",
    response_model=DataUseContractDeployedViews | None,
)
def list_contract_deployed_views(
    contract_id: int, db: DatabaseSession, current_user: CurrentUser
) -> DataUseContractDeployedViews | None:
    # Apply contract visibility before using the connection to read Unity Catalog metadata.
    contract = service.read_data_use_contract(contract_id, db, current_user)
    try:
        return read_deployed_views(db, contract)
    except (CredentialDecryptionError, httpx.HTTPError, ValueError) as error:
        logger.warning(
            "duc_view_inventory_unavailable contract_id=%s error_type=%s",
            contract_id,
            type(error).__name__,
        )
        raise HTTPException(
            503, "Unable to verify deployed views in Unity Catalog."
        ) from error


@router.post("/data-use-contracts/{contract_id}/deployment/retry", status_code=204)
def retry_contract_deployment(
    contract_id: int, db: DatabaseSession, current_user: CurrentUser
) -> Response:
    # Queue a retry while keeping the approved revision and owner decisions intact.
    deployment_state.retry_deployment(db, contract_id, current_user)
    return Response(status_code=204)


@router.post("/data-use-contract-access-requests", response_model=AccessRequestResult)
def save_access_request(
    data: AccessRequestDraftInput,
    db: DatabaseSession,
    current_user: CurrentUser,
) -> AccessRequestResult:
    # The browser uses the existing durable, requester-owned review model.
    return access_request_service.prepare(
        data.information, data.request_key, db, current_user
    )


@router.put(
    "/data-use-contract-access-requests/{review_id}", response_model=AccessRequestResult
)
def update_access_request(
    review_id: int,
    data: AccessRequestDraftInput,
    db: DatabaseSession,
    current_user: CurrentUser,
) -> AccessRequestResult:
    # Only an unsubmitted review with the current confirmation key may change.
    return access_request_service.update_draft(
        review_id, data.information, data.request_key, db, current_user
    )


@router.get(
    "/data-use-contract-access-requests/{review_id}", response_model=AccessRequestResult
)
def read_access_request(
    review_id: int, db: DatabaseSession, current_user: CurrentUser
) -> AccessRequestResult:
    # Saved requests are visible only to the requester who will confirm the intended usage.
    review = access_request_service.read_review(review_id, db, current_user)
    return access_request_service.result(review, db, current_user)


@router.post(
    "/data-use-contract-access-requests/{review_id}/submit",
    response_model=AccessRequestResult,
    responses={code: {"model": RevisionErrorResponse} for code in (403, 409, 422, 503)},
)
def submit_access_request(
    review_id: int,
    data: ConfirmAccessRequest,
    db: DatabaseSession,
    current_user: CurrentUser,
) -> AccessRequestResult:
    # Browser confirmation refers to the exact immutable review that was displayed.
    review = access_request_service.read_review(review_id, db, current_user)
    if review.request_key != str(data.request_key):
        raise HTTPException(409, "The confirmation does not match this review")
    return access_request_service.submit(data.request_key, db, current_user)


@router.post("/data-use-contracts/request-scope", response_model=RequestScopePreview)
def preview_request_scope(
    data: DataUseContractCreate, db: DatabaseSession, current_user: CurrentUser
) -> RequestScopePreview:
    # Continue loads the complete catalogue projection without submitting a contract.
    return service.preview_request_scope(data, db, current_user)


@router.post(
    "/data-use-contracts",
    response_model=DataUseContractResponse,
    status_code=status.HTTP_201_CREATED,
    responses={code: {"model": RevisionErrorResponse} for code in (403, 409, 422, 503)},
)
def create_data_use_contract(
    data: DataUseContractRequest,
    db: DatabaseSession,
    current_user: CurrentUser,
    request_key: Annotated[UUID | None, Header(alias="Idempotency-Key")] = None,
) -> DataUseContract:
    # The browser's reviewed-request path already has a key; direct REST callers may supply their own retry key.
    contract = service.create_data_use_contract(
        data, db, current_user, request_key=request_key
    )
    return service.read_data_use_contract(contract.id, db, current_user)


@router.get("/data-use-contracts", response_model=DataUseContractOverviewPage)
def list_data_use_contracts(
    db: DatabaseSession,
    current_user: CurrentUser,
    query: Annotated[DataUseContractOverviewQuery, Query()],
) -> DataUseContractOverviewPage:
    return service.list_data_use_contracts(db, current_user, query)


@router.get("/data-use-contracts/summary", response_model=DataUseContractSummary)
def summarize_data_use_contracts(
    db: DatabaseSession, current_user: CurrentUser, requested_by_me: bool = False
) -> DataUseContractSummary:
    return service.summarize_data_use_contracts(
        db, current_user, requested_by_me=requested_by_me
    )


@router.get(
    "/data-use-contracts/pending-reviews/me",
    response_model=DataUseContractPendingReviewPage,
)
def list_my_pending_reviews(
    db: DatabaseSession,
    current_user: CurrentUser,
    query: Annotated[DataUseContractPendingReviewQuery, Query()],
) -> DataUseContractPendingReviewPage:
    return service.list_my_pending_reviews(
        db,
        current_user,
        search=query.search,
        domain_id=query.domain_id,
        domain_ids=query.domain_ids,
        page=query.page,
        page_size=query.page_size,
        sort_by=query.sort_by,
        sort_direction=query.sort_direction,
    )


@router.get(
    "/data-use-contracts/reviews/me/summary",
    response_model=DataUseContractReviewSummary,
)
def summarize_my_reviews(
    db: DatabaseSession, current_user: CurrentUser
) -> DataUseContractReviewSummary:
    return service.summarize_my_reviews(db, current_user)


@router.get(
    "/data-use-contracts/completed-reviews/me",
    response_model=DataUseContractCompletedReviewPage,
)
def list_my_completed_reviews(
    db: DatabaseSession,
    current_user: CurrentUser,
    page: Annotated[int, Query(ge=1)] = 1,
    page_size: Annotated[int, Query(ge=1, le=100)] = 25,
) -> DataUseContractCompletedReviewPage:
    return service.list_my_completed_reviews(
        db, current_user, page=page, page_size=page_size
    )


@router.get(
    "/data-use-contracts/{contract_id}", response_model=DataUseContractDetailResponse
)
def read_data_use_contract(
    contract_id: int, db: DatabaseSession, current_user: CurrentUser
) -> DataUseContractDetailResponse:
    return service.read_data_use_contract_detail(contract_id, db, current_user)


@router.delete(
    "/data-use-contracts/{contract_id}",
    status_code=status.HTTP_204_NO_CONTENT,
)
def delete_data_use_contract(
    contract_id: int, db: DatabaseSession, current_user: CurrentUser
) -> Response:
    # The service enforces administrator authority even for non-HTTP callers.
    service.delete_data_use_contract(contract_id, db, current_user)
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.patch(
    "/data-use-contracts/{contract_id}", response_model=DataUseContractResponse
)
def update_data_use_contract(
    contract_id: int,
    data: DataUseContractUpdate,
    db: DatabaseSession,
    current_user: CurrentUser,
) -> DataUseContract:
    service.update_data_use_contract(contract_id, data, db, current_user)
    return service.read_data_use_contract(contract_id, db, current_user)


@router.post(
    "/data-use-contracts/{contract_id}/data-products/{data_product_id}/approve",
    response_model=DataUseContractResponse,
)
def approve_data_product(
    contract_id: int,
    data_product_id: int,
    data: DataUseContractApproveRequest,
    db: DatabaseSession,
    current_user: CurrentUser,
) -> DataUseContract:
    service.approve_data_product(
        contract_id,
        data_product_id,
        db,
        current_user,
        data.approval_comment,
        expected_revision_id=data.expected_revision_id,
        approved_scope_hash=data.approved_scope_hash,
        idempotency_key=data.idempotency_key,
        policies=data.policies,
        addendum_reason=data.addendum_reason,
    )
    return service.read_data_use_contract(contract_id, db, current_user)


@router.post(
    "/data-use-contracts/{contract_id}/data-products/{data_product_id}/admin-approve",
    response_model=DataUseContractResponse,
)
def admin_approve_data_product(
    contract_id: int,
    data_product_id: int,
    data: DataUseContractAdminApproveRequest,
    db: DatabaseSession,
    current_user: CurrentUser,
) -> DataUseContract:
    service.admin_approve_data_product(
        contract_id,
        data_product_id,
        db,
        current_user,
        data.approval_comment,
        expected_revision_id=data.expected_revision_id,
        approved_scope_hash=data.approved_scope_hash,
        idempotency_key=data.idempotency_key,
        policies=data.policies,
        addendum_reason=data.addendum_reason,
    )
    return service.read_data_use_contract(contract_id, db, current_user)


@router.post(
    "/data-use-contracts/{contract_id}/data-products/{data_product_id}/reject",
    response_model=DataUseContractResponse,
)
def reject_data_product(
    contract_id: int,
    data_product_id: int,
    data: DataUseContractRejectRequest,
    db: DatabaseSession,
    current_user: CurrentUser,
) -> DataUseContract:
    service.reject_data_product(
        contract_id,
        data_product_id,
        db,
        current_user,
        data.approval_comment,
        expected_revision_id=data.expected_revision_id,
        approved_scope_hash=data.approved_scope_hash,
        idempotency_key=data.idempotency_key,
    )
    return service.read_data_use_contract(contract_id, db, current_user)


# Revision resources reuse the contract router and its existing /api registration conventions.
router.include_router(revision_router)
