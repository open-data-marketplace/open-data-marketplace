from datetime import date, datetime
from typing import Annotated, Literal, Self
from uuid import UUID

from pydantic import (
    BaseModel,
    ConfigDict,
    Field,
    JsonValue,
    StringConstraints,
    field_validator,
    model_validator,
)

from app.data_products.schemas import DataProductResponse
from app.data_use_contracts.revision_schemas import (
    AccessPolicyDocument,
    BundleBinding,
    ClassificationCode,
    MaskingPolicyOption,
    TableBinding,
    Text,
)
from app.data_use_contracts.status import (
    DataUseContractApprovalStatus,
    DataUseContractStatus,
    DeploymentState,
    RequestRiskLevel,
)
from app.use_cases.schemas import UseCaseResponse
from app.users.schemas import UserIdentity

NonBlankText = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1)]


class _ContractInformation(BaseModel):
    model_config = ConfigDict(extra="forbid")

    purpose: NonBlankText
    justification: NonBlankText
    start_date: date
    end_date: date | None = None

    @model_validator(mode="after")
    def validate_date_range(self) -> Self:
        if self.end_date is not None and self.end_date < self.start_date:
            raise ValueError("End date must not be before start date")
        return self


class ReviewedRequestScope(BaseModel):
    # The review binds policy decisions to the catalogue projection the requester was shown.
    model_config = ConfigDict(extra="forbid")

    fingerprint: Annotated[str, StringConstraints(pattern=r"^[0-9a-f]{64}$")]
    policies: AccessPolicyDocument


class RequestScopePreview(BaseModel):
    # A preview contains metadata and initial decisions without assigning a contract identity.
    fingerprint: str
    odcs_document: dict[str, JsonValue]
    bindings: list[TableBinding]
    bundles: list[BundleBinding] = Field(
        default_factory=list, exclude_if=lambda value: not value
    )
    policies: AccessPolicyDocument
    masking_catalog: list[MaskingPolicyOption]
    product_classifications: dict[int, ClassificationCode] = Field(default_factory=dict)


class DataUseContractCreate(_ContractInformation):
    use_case_activity_id: int = Field(gt=0)
    data_product_ids: list[Annotated[int, Field(gt=0)]] = Field(min_length=1)

    @field_validator("data_product_ids")
    @classmethod
    def validate_unique_data_products(cls, values: list[int]) -> list[int]:
        if len(values) != len(set(values)):
            raise ValueError("Data product IDs must be unique")
        return values


class DataUseContractRequest(DataUseContractCreate):
    # Browser and saved-review submissions may carry the complete reviewed projection.
    reviewed_scope: ReviewedRequestScope | None = Field(
        default=None, exclude_if=lambda value: value is None
    )


class DataUseContractUpdate(_ContractInformation):
    """Replace editable information; Use Case and included products are fixed."""


class DataUseContractApprovalRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    approval_status: Literal["approved", "rejected"]
    approval_comment: str | None = None

    @model_validator(mode="after")
    def require_rejection_comment(self) -> Self:
        if self.approval_status == "rejected" and (
            self.approval_comment is None or not self.approval_comment.strip()
        ):
            raise ValueError("A rejection comment is required")
        return self


class DataUseContractApprovalResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True, extra="forbid")

    decision_revision_id: int | None = None
    approved_scope_hash: str | None = None
    approval_status: DataUseContractApprovalStatus
    approval_comment: str | None
    approved_or_rejected_at: datetime | None
    decision_actor_user_id: int | None
    decision_actor: UserIdentity | None
    is_admin_override: bool


class DataUseContractDataProductResponse(DataUseContractApprovalResponse):
    id: int
    data_use_contract_id: int
    data_product_id: int
    data_product: DataProductResponse
    data_product_owner_id: int
    data_product_owner: UserIdentity
    created_at: datetime
    updated_at: datetime


class DataUseContractActivity(BaseModel):
    # Include the selected Activity wherever the contract presents its business context.
    model_config = ConfigDict(from_attributes=True)

    id: int
    name: str
    description: str


class DataUseContractResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True, extra="forbid")

    current_revision_id: int | None = None
    effective_revision_id: int | None = None
    implemented_revision_id: int | None = None
    id: int
    status: DataUseContractStatus
    request_risk: RequestRiskLevel | None = None
    deployment_state: DeploymentState | None = None
    deployment_attempts: int = 0
    deployment_next_attempt_at: datetime | None = None
    deployment_error: str | None = None
    use_case_id: int
    use_case: UseCaseResponse
    use_case_activity_id: int
    use_case_activity: DataUseContractActivity
    purpose: str
    justification: str
    start_date: date
    end_date: date | None
    requested_by_user_id: int | None
    requested_by: UserIdentity | None
    requested_by_agent_id: int | None = None
    requested_by_agent_name: str | None = None
    data_products: list[DataUseContractDataProductResponse]
    created_at: datetime
    updated_at: datetime


class RevisionDecisionFields(BaseModel):
    # Historical contracts may omit these; revision-bearing contracts require optimistic confirmation.
    expected_revision_id: int | None = Field(default=None, gt=0)
    approved_scope_hash: str | None = Field(default=None, pattern=r"^[a-f0-9]{64}$")
    idempotency_key: UUID | None = None


class ApprovalAddendumFields(RevisionDecisionFields):
    # Staged restrictions and their motivation are saved only with a successful approval.
    policies: AccessPolicyDocument | None = None
    addendum_reason: Text | None = None

    @model_validator(mode="after")
    def require_addendum_reason(self) -> Self:
        if self.policies is not None and self.addendum_reason is None:
            raise ValueError("A reason for scope changes is required")
        if self.policies is None and self.addendum_reason is not None:
            raise ValueError("Scope changes are required with an addendum reason")
        return self


class DataUseContractApproveRequest(ApprovalAddendumFields):
    model_config = ConfigDict(extra="forbid")

    approval_comment: str | None = None


class DataUseContractAdminApproveRequest(ApprovalAddendumFields):
    model_config = ConfigDict(extra="forbid")

    approval_comment: NonBlankText


class DataUseContractRejectRequest(RevisionDecisionFields):
    model_config = ConfigDict(extra="forbid")

    approval_comment: NonBlankText


DataUseContractSortField = Literal[
    "created_at", "submitted_at", "start_date", "end_date", "status", "last_activity_at"
]
SortDirection = Literal["asc", "desc"]


class DataUseContractOverviewQuery(BaseModel):
    # Reject retired pagination formats instead of silently ignoring them.
    model_config = ConfigDict(extra="forbid")

    search: str = Field(default="", max_length=255)
    status: DataUseContractStatus | None = None
    use_case_id: int | None = Field(default=None, gt=0)
    domain_id: int | None = Field(default=None, gt=0)
    domain_ids: list[Annotated[int, Field(gt=0)]] = Field(default_factory=list)
    submitted_by_user_id: int | None = Field(default=None, gt=0)
    requested_by_me: bool = False
    pending_my_approval: bool = False
    odcs_state: (
        Literal[
            "requested",
            "under_amendment",
            "awaiting_approval",
            "approved",
            "implemented",
            "rejected",
        ]
        | None
    ) = None
    data_product_id: int | None = Field(default=None, gt=0)
    page: int = Field(default=1, ge=1)
    page_size: int = Field(default=25, ge=1, le=100)
    sort_by: DataUseContractSortField = "created_at"
    sort_direction: SortDirection = "desc"

    def pagination(self) -> tuple[int, int, int]:
        # Every overview page uses the same bounded page size and one-based page number.
        return (self.page - 1) * self.page_size, self.page_size, self.page


class DataUseContractOverviewUseCase(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    name: str
    description: str


class DataUseContractOverviewUser(BaseModel):
    kind: Literal["user", "agent"] = "user"
    id: int
    display_name: str


class DataUseContractOverviewDomain(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    name: str


class DataProductAssetOverviewItem(BaseModel):
    asset_type: str
    label: str
    count: int


class DataUseContractOverviewDataProduct(BaseModel):
    id: int
    name: str
    description: str
    domain: DataUseContractOverviewDomain
    asset_overview: list[DataProductAssetOverviewItem]


class DataUseContractApprovalSummary(BaseModel):
    total: int = 0
    pending: int = 0
    approved: int = 0
    rejected: int = 0


class DataUseContractDetailDataProductResponse(DataUseContractDataProductResponse):
    # Readers receive explicit copied-owner and administrator capabilities, rather than inferring them in the client.
    can_edit_scope: bool = False
    can_review: bool = False
    can_admin_approve: bool = False
    domain: DataUseContractOverviewDomain


class DataUseContractDetailResponse(DataUseContractResponse):
    data_products: list[DataUseContractDetailDataProductResponse]
    approval_summary: DataUseContractApprovalSummary


class DataUseContractDeployedViews(BaseModel):
    catalog: str
    schema_name: str
    views: list[str]


class DataUseContractPendingReview(BaseModel):
    data_product_id: int
    data_product_name: str
    data_product_owner: DataUseContractOverviewUser


class DataUseContractScopeSummary(BaseModel):
    # Counts describe this immutable revision's output, never today's source catalogue.
    revision_number: int
    validation_status: Literal["valid", "invalid", "unknown"] = "unknown"
    table_count: int | None = None
    projected_column_count: int | None = None
    bundle_count: int | None = None
    included_bundle_count: int | None = None


class DataUseContractOdcsSummary(BaseModel):
    current: DataUseContractScopeSummary | None = None
    effective: DataUseContractScopeSummary | None = None
    implemented: DataUseContractScopeSummary | None = None
    workflow_state: (
        Literal[
            "requested",
            "under_amendment",
            "awaiting_approval",
            "approved",
            "implemented",
            "rejected",
        ]
        | None
    ) = None
    addendum_count: int = 0


class DataUseContractOverviewApproval(BaseModel):
    # Copied owners retain their assignment even if the Product's current owner changes.
    data_product_id: int
    data_product_name: str
    owner: DataUseContractOverviewUser
    status: DataUseContractApprovalStatus
    decided_at: datetime | None = None
    reapproval_required: bool = False


class DataUseContractOverviewItem(BaseModel):
    id: int
    reference: str
    purpose: str
    status: DataUseContractStatus
    use_case: DataUseContractOverviewUseCase
    use_case_activity: DataUseContractActivity
    data_products: list[DataUseContractOverviewDataProduct]
    submitted_by: DataUseContractOverviewUser
    submitted_at: datetime
    start_date: date
    end_date: date | None
    approval_summary: DataUseContractApprovalSummary
    pending_reviews: list[DataUseContractPendingReview]
    owner_approval_summary: DataUseContractApprovalSummary = Field(
        default_factory=DataUseContractApprovalSummary
    )
    odcs: DataUseContractOdcsSummary = Field(default_factory=DataUseContractOdcsSummary)
    approvals: list[DataUseContractOverviewApproval] = Field(default_factory=list)
    requires_my_review: bool = False
    review_data_product_id: int | None = None
    last_activity_at: datetime | None = None


class DataUseContractOverviewPage(BaseModel):
    items: list[DataUseContractOverviewItem]
    total: int
    page: int
    page_size: int
    total_pages: int


class DataUseContractSummary(BaseModel):
    # Personal counts are contracts, not the number of assigned product decisions.
    my_reviews: int = 0
    my_requests: int = 0
    total: int
    proposed: int
    approved: int
    rejected: int
    implemented: int


class DataUseContractPendingReviewProduct(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    name: str
    icon: str | None
    domain: DataUseContractOverviewDomain


class DataUseContractPendingReviewQuery(BaseModel):
    search: str = Field(default="", max_length=255)
    domain_id: int | None = Field(default=None, gt=0)
    domain_ids: list[Annotated[int, Field(gt=0)]] = Field(default_factory=list)
    page: int = Field(default=1, ge=1)
    page_size: int = Field(default=25, ge=1, le=100)
    sort_by: Literal["submitted_at", "start_date"] = "submitted_at"
    sort_direction: SortDirection = "asc"


class DataUseContractReviewSummary(BaseModel):
    pending: int
    approved: int
    rejected: int
    completed_by_me: int


class DataUseContractMyPendingReview(BaseModel):
    current_revision_id: int | None = None
    approval_id: int
    task_type: Literal["data-use-contract-approval"] = "data-use-contract-approval"
    contract_id: int
    reference: str
    use_case: DataUseContractOverviewUseCase
    use_case_activity_name: str | None = None
    data_product: DataUseContractPendingReviewProduct
    submitted_by: DataUseContractOverviewUser
    submitted_at: datetime
    start_date: date
    purpose: str
    justification: str
    days_pending: int
    approval_status: Literal["pending"] = "pending"


class DataUseContractPendingReviewPage(BaseModel):
    items: list[DataUseContractMyPendingReview]
    total: int
    page: int
    page_size: int
    total_pages: int


class DataUseContractMyCompletedReview(BaseModel):
    approval_id: int
    task_type: Literal["data-use-contract-approval"] = "data-use-contract-approval"
    contract_id: int
    reference: str
    use_case: DataUseContractOverviewUseCase
    data_product: DataUseContractPendingReviewProduct
    approval_status: Literal["approved", "rejected"]
    decision_date: datetime | None


class DataUseContractCompletedReviewPage(BaseModel):
    items: list[DataUseContractMyCompletedReview]
    total: int
    page: int
    page_size: int
    total_pages: int
