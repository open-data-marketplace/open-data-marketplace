"""One coherent, additive catalogue read contract for Cards, List and portfolio KPIs."""

from decimal import Decimal
from enum import StrEnum
from typing import Annotated, Literal

from fastapi import Query
from pydantic import BaseModel, Field

from app.business_values.enums import Frequency, RecurrencePeriod
from app.use_cases.schemas import UseCaseResponse
from app.use_cases.strategic_definitions import (
    StrategicDriverCode,
    StrategicImportanceFilter,
)

ExposureStatus = Literal[
    "at_risk", "attention", "healthy", "not_monitored", "no_data_products"
]


class OverviewSort(StrEnum):
    # All sort choices are applied before paging with a stable Use Case identity tie-breaker.
    NAME_ASC = "name-asc"
    NAME_DESC = "name-desc"
    RECENT = "recent"
    IMPORTANCE = "importance"
    ANNUAL_VALUE = "annual-value"
    QUALITY = "quality"


ValueAvailability = Literal["quantitative", "qualitative", "unregistered"]


class OverviewFilters(BaseModel):
    # OR applies within a filter; each selected dimension further narrows the same portfolio.
    search: Annotated[str, Query(max_length=255)] = ""
    sort: OverviewSort = OverviewSort.NAME_ASC
    offset: Annotated[int, Query(ge=0)] = 0
    limit: Annotated[int, Query(ge=1, le=100)] = 6
    domain_ids: Annotated[list[int], Query(max_length=100)] = Field(
        default_factory=list
    )
    statuses: Annotated[list[Literal["proposed", "active", "retired"]], Query()] = (
        Field(default_factory=list)
    )
    types: Annotated[list[Literal["offensive", "defensive"]], Query()] = Field(
        default_factory=list
    )
    strategic_importances: Annotated[
        list[StrategicImportanceFilter], Query(max_length=5)
    ] = Field(default_factory=list)
    strategic_drivers: Annotated[list[StrategicDriverCode], Query(max_length=7)] = (
        Field(default_factory=list)
    )
    quality_statuses: Annotated[list[ExposureStatus], Query(max_length=5)] = Field(
        default_factory=list
    )
    business_values: Annotated[list[ValueAvailability], Query(max_length=3)] = Field(
        default_factory=list
    )


class AnnualValueSummary(BaseModel):
    # Financial units are explicit ISO codes; never convert, annualize or claim realized benefits.
    amount: Decimal | None
    currency: str | None
    complete: bool
    eligible_benefits: int
    excluded_benefits: int
    use_cases_without_eligible_value: int
    reason: str | None


class BusinessValueSummary(BaseModel):
    # Prefer the oldest quantitative benefit, otherwise oldest qualitative; no arbitrary cross-unit sums.
    type: Literal["quantitative", "qualitative", "unregistered"]
    benefit_id: int | None = None
    name: str | None = None
    amount: Decimal | None = None
    unit: str | None = None
    frequency: Frequency | None = None
    recurrence_period: RecurrencePeriod | None = None
    additional_benefits: int = 0


class QualityExposure(BaseModel):
    # The first four categories partition visible dependencies; gaps additionally survive Red/Amber precedence.
    status: ExposureStatus
    label: str
    total_data_products: int
    red_products: int
    amber_products: int
    green_products: int
    unmonitored_products: int
    monitoring_gap_products: int


class ExposureProduct(BaseModel):
    # Authorized dependency identities let readers inspect existing Product details without another per-card API.
    id: int
    name: str
    rag_status: Literal["red", "amber", "green", "unknown"]
    monitoring_gap: bool


class UseCaseOverviewItem(UseCaseResponse):
    data_quality_products: list[ExposureProduct] = Field(default_factory=list)
    domain_name: str
    owner_name: str
    business_value_summary: BusinessValueSummary
    # Distinct contract Products match the detail tab; DQ retains its direct-link dependency scope.
    linked_data_product_count: int
    data_quality_exposure: QualityExposure


class PortfolioSummary(BaseModel):
    total_use_cases: int
    critical_use_cases: int
    expected_annual_value: AnnualValueSummary
    critical_with_dq_risks: int


class UseCaseOverviewPage(BaseModel):
    # Offset/limit match the established catalogue APIs; totals describe the full filtered selection.
    items: list[UseCaseOverviewItem]
    total: int
    summary: PortfolioSummary
    offset: int
    limit: int
