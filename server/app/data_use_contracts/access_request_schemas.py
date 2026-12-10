"""Review and submit contracts share the existing governed request information."""

from typing import Literal, Self
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, model_validator

from app.data_use_contracts.schemas import (
    DataUseContractCreate,
    DataUseContractRequest,
    RequestScopePreview,
)
from app.data_use_contracts.status import DataUseContractStatus


class AccessRequestProduct(BaseModel):
    # Names and approval owners make the requested scope understandable before submission.
    id: int
    name: str
    owner_id: int
    owner_name: str


class AccessRequestSummary(BaseModel):
    use_case_id: int
    use_case_name: str
    use_case_activity_id: int
    use_case_activity_name: str
    products: list[AccessRequestProduct]


class AccessRequestResult(BaseModel):
    id: int
    request_key: UUID
    state: Literal["review_required", "submitted"]
    information: DataUseContractRequest
    summary: AccessRequestSummary
    contract_id: int | None = None
    reference: str | None = None
    status: DataUseContractStatus | None = None
    review_url: str
    contract_url: str | None = None
    scope_preview: RequestScopePreview | None = Field(
        default=None, exclude_if=lambda value: value is None
    )
    access_provisioned: Literal[False] = False


class RequestDataProductAccessInput(BaseModel):
    """Prepare first, then submit the saved scope only after the requester reviews it."""

    model_config = ConfigDict(extra="forbid")
    action: Literal["prepare", "submit"] = "prepare"
    request_key: UUID
    information: DataUseContractCreate | None = None
    confirmed: bool = False

    @model_validator(mode="after")
    def validate_stage(self) -> Self:
        # Submission cannot replace the reviewed purpose, dates, Use Case or products.
        if self.action == "prepare" and (self.information is None or self.confirmed):
            raise ValueError(
                "Preparation requires request information and no confirmation"
            )
        if self.action == "submit" and (
            self.information is not None or not self.confirmed
        ):
            raise ValueError("Submission requires confirmation of the saved request")
        if self.information is not None and len(self.information.data_product_ids) > 50:
            raise ValueError("At most 50 data products can be requested together")
        return self


class AccessRequestDraftInput(BaseModel):
    # Browser saves can carry reviewed decisions without changing the existing agent request input.
    model_config = ConfigDict(extra="forbid")
    request_key: UUID
    information: DataUseContractRequest


class ConfirmAccessRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    confirmed: Literal[True]
    request_key: UUID
