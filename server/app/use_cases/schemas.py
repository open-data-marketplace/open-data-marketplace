from datetime import datetime
from typing import Literal, Self

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from app.data_products.schemas import DataProductResponse
from app.domains.schemas import DomainResponse
from app.use_cases.strategic_schemas import (
    StrategicAssessmentResponse,
    StrategicFields,
    StrategicPatch,
)
from app.users.schemas import UserIdentity


class UseCaseWrite(StrategicFields):
    model_config = ConfigDict(extra="forbid")

    name: str = Field(min_length=1, max_length=255)
    description: str = Field(min_length=1)
    business_objective: str = Field(min_length=1)
    type: Literal["offensive", "defensive"]
    use_case_owner_id: int = Field(gt=0)
    domain_id: int = Field(gt=0)
    status: Literal["proposed", "active", "retired"] = "proposed"
    business_term_ids: list[int] = Field(default_factory=list, max_length=200)

    @field_validator("business_term_ids")
    @classmethod
    def validate_business_term_ids(cls, values: list[int]) -> list[int]:
        if any(value <= 0 for value in values) or len(values) != len(set(values)):
            raise ValueError("Business term IDs must be positive and unique")
        return values


class UseCasePatch(StrategicPatch):
    # PATCH preserves omitted core fields and validates the complete assessment in the service.
    model_config = ConfigDict(extra="forbid")
    name: str | None = Field(default=None, min_length=1, max_length=255)
    description: str | None = Field(default=None, min_length=1)
    business_objective: str | None = Field(default=None, min_length=1)
    type: Literal["offensive", "defensive"] | None = None
    use_case_owner_id: int | None = Field(default=None, gt=0)
    domain_id: int | None = Field(default=None, gt=0)
    status: Literal["proposed", "active", "retired"] | None = None
    business_term_ids: list[int] | None = Field(default=None, max_length=200)

    @model_validator(mode="after")
    def validate_core_fields(self) -> Self:
        # Required existing fields can be omitted, but cannot be explicitly removed.
        for field in self.model_fields_set - {
            "strategic_importance",
            "strategic_justification",
            "strategic_drivers",
        }:
            if getattr(self, field) is None:
                raise ValueError(f"{field} cannot be null")
        if self.business_term_ids is not None:
            UseCaseWrite.validate_business_term_ids(self.business_term_ids)
        return self


class UseCaseResponse(StrategicAssessmentResponse):
    model_config = ConfigDict(from_attributes=True, extra="forbid")

    id: int
    name: str
    description: str
    business_objective: str
    type: Literal["offensive", "defensive"]
    use_case_owner_id: int
    domain_id: int
    status: Literal["proposed", "active", "retired"]
    created_at: datetime
    updated_at: datetime


class UseCasePageResponse(BaseModel):
    items: list[UseCaseResponse]
    total: int


class UseCaseBusinessTermResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    name: str
    glossary_id: int
    definition: str
    status: Literal["draft", "published"]


class UseCaseDetailResponse(UseCaseResponse):
    business_terms: list[UseCaseBusinessTermResponse]
    owner: UserIdentity
    domain: DomainResponse


class UseCaseContractDataProduct(DataProductResponse):
    domain: DomainResponse
    owner: UserIdentity
    contract_count: int


class UseCaseContractDataProductPage(BaseModel):
    items: list[UseCaseContractDataProduct]
    total: int


class UseCaseContextRequest(BaseModel):
    """Accept bounded plain-text context extracted from the author's rich-text input."""

    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    context: str = Field(min_length=1, max_length=20000)
    # A selected Data Domain enriches the draft without becoming generated metadata.
    domain_id: int | None = Field(default=None, gt=0)


class UseCaseContextDraft(StrategicFields):
    """Suggest narrative and strategic fields; assessment and saving remain author decisions."""

    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    name: str = Field(min_length=1, max_length=255)
    description: str = Field(min_length=1, max_length=10000)
    business_objective: str = Field(min_length=1, max_length=10000)
