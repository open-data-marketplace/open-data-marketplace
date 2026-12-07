"""Validated CDE writes and minimal, related catalogue summaries."""

from datetime import UTC, date, datetime
from typing import Annotated, Literal, Self

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from app.critical_data_elements.enums import CDEStatus, Criticality

Identifier = Annotated[int, Field(gt=0, le=2147483647)]
Justification = Annotated[str, Field(min_length=1, max_length=10000)]


class CDECreate(BaseModel):
    # Scope and creator are set once; approval can only come from a lifecycle operation.
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    business_term_id: Identifier
    data_domain_id: Identifier | None = None
    criticality: Criticality
    justification: Justification
    business_impact: str | None = Field(default=None, max_length=10000)
    owner_id: Identifier | None = None
    steward_id: Identifier | None = None
    review_date: date | None = None


class CDEPatch(BaseModel):
    # Explicit null clears optional metadata, while omitted fields stay unchanged.
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    criticality: Criticality | None = None
    justification: Justification | None = None
    business_impact: str | None = Field(default=None, max_length=10000)
    owner_id: Identifier | None = None
    steward_id: Identifier | None = None
    review_date: date | None = None

    @model_validator(mode="after")
    def required_metadata(self) -> Self:
        # Required governance reasoning must never disappear during a partial edit.
        for name in self.model_fields_set & {"criticality", "justification"}:
            if getattr(self, name) is None:
                raise ValueError(f"{name} cannot be null")
        return self


class CatalogueSummary(BaseModel):
    # Related catalogue names are read live, never copied into the CDE table.
    model_config = ConfigDict(from_attributes=True)
    id: int
    name: str


class CDEResponse(BaseModel):
    # User references expose identifiers only, excluding credentials and contact information.
    model_config = ConfigDict(from_attributes=True)
    id: int
    business_term_id: int
    data_domain_id: int | None
    scope: Literal["ENTERPRISE", "DOMAIN"]
    is_enterprise: bool
    criticality: Criticality
    justification: str
    business_impact: str | None
    owner_id: int | None
    steward_id: int | None
    status: CDEStatus
    approved_by: int | None
    approved_at: datetime | None
    retired_by: int | None
    retired_at: datetime | None
    review_date: date | None
    created_by: int
    row_version: int
    business_term: CatalogueSummary
    data_domain: CatalogueSummary | None
    created_at: datetime
    updated_at: datetime

    @field_validator(
        "created_at", "updated_at", "approved_at", "retired_at", mode="after"
    )
    @classmethod
    def utc_timestamp(cls, value: datetime | None) -> datetime | None:
        # MySQL stores UTC-naive timestamps; the API explicitly communicates their UTC interpretation.
        return (
            value.replace(tzinfo=UTC)
            if value is not None and value.tzinfo is None
            else value
        )


class CDEPage(BaseModel):
    # Match the existing offset/limit catalogue pagination contract.
    items: list[CDEResponse]
    total: int
    offset: int
    limit: int


class CDEFilters(BaseModel):
    # Enterprise-only true means SQL IS NULL; omission means no scope restriction.
    offset: int = Field(default=0, ge=0)
    limit: int = Field(default=25, ge=1, le=100)
    search: str | None = Field(default=None, max_length=255)
    sort: Literal["updated", "name-asc", "name-desc", "review"] = "updated"
    due_for_review: bool = False
    business_term_id: Identifier | None = None
    data_domain_id: Identifier | None = None
    data_domain_ids: list[Identifier] = Field(default_factory=list)
    enterprise_only: bool | None = None
    criticality: Criticality | None = None
    status: CDEStatus | None = None
    owner_id: Identifier | None = None
    steward_id: Identifier | None = None
    review_date: date | None = None
    review_date_from: date | None = None
    review_date_to: date | None = None

    @model_validator(mode="after")
    def consistent_filters(self) -> Self:
        # Contradictory scope/date requests are validation errors instead of misleading empty results.
        if self.enterprise_only and (
            self.data_domain_id is not None or self.data_domain_ids
        ):
            raise ValueError("enterprise_only cannot be combined with data_domain_id")
        if (
            self.review_date_from
            and self.review_date_to
            and self.review_date_from > self.review_date_to
        ):
            raise ValueError("review_date_from must not follow review_date_to")
        return self


class CDEStatistics(BaseModel):
    # Catalogue totals use the same visibility rules as individual designations.
    total: int
    enterprise: int
    domain: int
    due_for_review: int


class CDEPermissions(BaseModel):
    # Effective actions come from existing governance policy, never frontend role guesses.
    edit: bool
    approve: bool
    retire: bool
    reactivate: bool


class CDEOptions(BaseModel):
    # Only scopes the current actor can manage are offered when designating a term.
    enterprise: bool
    domains: list[CatalogueSummary]
