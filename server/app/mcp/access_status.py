"""Read submitted access requests using requester identity, never domain authority."""

from datetime import date, datetime
from typing import Literal

from fastapi import HTTPException
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import func, select
from sqlalchemy.orm import Session, joinedload, selectinload

from app.authorization.principal import AgentPrincipal, Principal
from app.data_use_contracts.models import DataUseContract, DataUseContractDataProduct
from app.data_use_contracts.schemas import DataUseContractApprovalSummary
from app.data_use_contracts.status import (
    DataUseContractApprovalStatus,
    DataUseContractStatus,
)
from app.mcp.config import settings
from app.mcp.schemas import OwnerSummary
from app.use_cases.model import UseCaseActivity
from app.users.model import User


class GetAccessRequestStatusInput(BaseModel):
    """Omitting the contract ID lists only the caller's submitted requests."""

    model_config = ConfigDict(extra="forbid")
    contract_id: int | None = Field(default=None, gt=0)
    status: DataUseContractStatus | None = None
    limit: int = Field(default=10, ge=1, le=50)
    offset: int = Field(default=0, ge=0, le=10000)


class AccessApprovalStatus(BaseModel):
    """Expose recorded decisions and responsible owners without full user profiles."""

    data_product_id: int
    data_product_name: str
    owner: OwnerSummary
    status: DataUseContractApprovalStatus
    comment: str | None
    decided_at: datetime | None
    decision_actor: OwnerSummary | None
    is_admin_override: bool


class AccessRequestStatus(BaseModel):
    """A submitted contract receipt and its current product approval decisions."""

    contract_id: int
    reference: str
    status: DataUseContractStatus
    use_case_id: int
    use_case_name: str
    purpose: str
    justification: str
    start_date: date
    end_date: date | None
    submitted_at: datetime
    updated_at: datetime
    url: str
    approval_summary: DataUseContractApprovalSummary
    approvals: list[AccessApprovalStatus]
    access_provisioned: Literal[False] = False


class AccessRequestStatusResponse(BaseModel):
    """Pagination counts are restricted to the authenticated caller's own history."""

    items: list[AccessRequestStatus] = Field(default_factory=list)
    total: int = 0
    limit: int
    offset: int
    has_more: bool = False
    scope: Literal["own_requests"] = "own_requests"
    warnings: list[str] = Field(default_factory=list)


def _owner(user: User) -> OwnerSummary:
    # A status receipt needs the approver's display name without expanding a complete catalogue profile.
    return OwnerSummary(
        user_id=user.id,
        display_name=" ".join(filter(None, (user.firstname, user.lastname)))
        or user.username,
    )


def _receipt(contract: DataUseContract) -> AccessRequestStatus:
    # Read stored owner snapshots and decisions; never recompute approval or provisioning status.
    approvals = [
        AccessApprovalStatus(
            data_product_id=row.data_product_id,
            data_product_name=row.data_product.name,
            owner=_owner(row.data_product_owner),
            status=row.approval_status,
            comment=row.approval_comment,
            decided_at=row.approved_or_rejected_at,
            decision_actor=_owner(row.decision_actor) if row.decision_actor else None,
            is_admin_override=row.is_admin_override,
        )
        for row in sorted(contract.data_products, key=lambda row: row.data_product_id)
    ]
    return AccessRequestStatus(
        contract_id=contract.id,
        reference=f"DUC-{contract.id:04d}",
        status=contract.status,
        use_case_id=contract.use_case_id,
        use_case_name=contract.use_case.name,
        purpose=contract.purpose,
        justification=contract.justification,
        start_date=contract.start_date,
        end_date=contract.end_date,
        submitted_at=contract.created_at,
        updated_at=contract.updated_at,
        url=(
            f"{settings.marketplace_base_url.rstrip('/')}/"
            if settings.marketplace_base_url
            else ""
        )
        + f"#data-use-contracts/{contract.id}",
        approval_summary=DataUseContractApprovalSummary(
            total=len(approvals),
            pending=sum(row.status == "pending" for row in approvals),
            approved=sum(row.status == "approved" for row in approvals),
            rejected=sum(row.status == "rejected" for row in approvals),
        ),
        approvals=approvals,
    )


def get_access_request_status(
    data: GetAccessRequestStatusInput, db: Session, actor: Principal
) -> AccessRequestStatusResponse:
    # Requester identity is independent from the credential issuer and catalogue domain.
    statement = select(DataUseContract).where(
        DataUseContract.requested_by_agent_id == actor.agent_id
        if isinstance(actor, AgentPrincipal)
        else DataUseContract.requested_by_user_id == actor.id
    )
    if data.contract_id is not None:
        statement = statement.where(DataUseContract.id == data.contract_id)
    if data.status is not None:
        statement = statement.where(DataUseContract.status == data.status)
    total = db.scalar(select(func.count()).select_from(statement.subquery())) or 0
    if data.contract_id is not None and not total:
        raise HTTPException(404, "Access request not found")

    # Load the bounded page's approval metadata together to avoid per-product queries.
    rows = db.scalars(
        statement.options(
            joinedload(DataUseContract.use_case_activity).joinedload(
                UseCaseActivity.use_case
            ),
            selectinload(DataUseContract.data_products).joinedload(
                DataUseContractDataProduct.data_product
            ),
            selectinload(DataUseContract.data_products).joinedload(
                DataUseContractDataProduct.data_product_owner
            ),
            selectinload(DataUseContract.data_products).joinedload(
                DataUseContractDataProduct.decision_actor
            ),
        )
        .order_by(DataUseContract.created_at.desc(), DataUseContract.id.desc())
        .offset(data.offset)
        .limit(data.limit)
        .execution_options(populate_existing=True)
    )
    items = [_receipt(row) for row in rows]
    return AccessRequestStatusResponse(
        items=items,
        total=total,
        limit=data.limit,
        offset=data.offset,
        has_more=data.offset + len(items) < total,
    )
