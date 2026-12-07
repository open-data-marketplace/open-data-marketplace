"""Strict MCP contracts for read-only Data Management Maturity analysis."""

from datetime import UTC, datetime
from typing import Annotated, Literal, Self

from pydantic import BaseModel, ConfigDict, Field, model_validator

from app.data_management_maturity.definitions import KPIDefinition, KpiKey
from app.data_management_maturity.schemas import (
    Attribution,
    AttributionScope,
    ContextSectionName,
    EvaluationMetadata,
    GovernanceContext,
    Metric,
    Overview,
    RecordExplanation,
)
from app.mcp.config import settings

PositiveEntityId = Annotated[int, Field(gt=0, le=2_147_483_647)]
MaturityEntityType = Literal[
    "use_case", "data_product", "data_asset", "critical_data_element"
]
_CONTEXT_SECTIONS: dict[MaturityEntityType, frozenset[ContextSectionName]] = {
    "use_case": frozenset({"business_values", "data_use_contracts"}),
    "data_product": frozenset(
        {
            "data_use_contracts",
            "consuming_use_cases",
            "discovery_use_cases",
            "business_terms",
            "assets",
        }
    ),
    "data_asset": frozenset(
        {"source_system", "attribution", "ownership", "containment"}
    ),
    "critical_data_element": frozenset({"business_terms", "designation", "approval"}),
}


class MaturityInput(BaseModel):
    model_config = ConfigDict(extra="forbid")


class ListMaturityIndicatorsInput(MaturityInput):
    """The definition catalogue does not accept filters or historical dates."""


class MaturityIndicatorsResponse(BaseModel):
    scope: Literal["enterprise"] = "enterprise"
    mode: Literal["current_live"] = "current_live"
    evaluated_at: datetime
    definitions: list[KPIDefinition]
    limitations: list[str]

    @classmethod
    def current(cls, definitions: list[KPIDefinition]) -> "MaturityIndicatorsResponse":
        # A timestamp identifies when the static, versioned policy catalogue was read.
        return cls(
            evaluated_at=datetime.now(UTC),
            definitions=definitions,
            limitations=[
                "Measurements describe current catalogue state only; no historical date filters or overall score are provided.",
                "Contractual coverage is not runtime usage.",
                "Meaningful Business Value is deterministic completeness, not verified financial benefit.",
            ],
        )


class MaturityOverviewInput(MaturityInput):
    domain_ids: list[PositiveEntityId] | None = Field(
        default=None, max_length=settings.max_filter_list_length
    )
    domain_scope: Literal["direct", "descendants"] = "direct"
    kpi_keys: list[KpiKey] | None = Field(default=None, min_length=1, max_length=6)
    include_enterprise_shared: bool | None = None
    include_unassigned: bool | None = None

    @model_validator(mode="after")
    def validate_unique_filters(self) -> Self:
        # Duplicate selections obscure the exact applied scope and KPI set.
        if self.domain_ids is not None and len(set(self.domain_ids)) != len(
            self.domain_ids
        ):
            raise ValueError("domain_ids must be distinct")
        if self.kpi_keys is not None and len(set(self.kpi_keys)) != len(self.kpi_keys):
            raise ValueError("kpi_keys must be distinct")
        return self


class MaturityRecordsInput(MaturityInput):
    kpi_key: KpiKey
    population: Literal["numerator", "denominator"] = "numerator"
    domain_ids: list[PositiveEntityId] | None = Field(
        default=None, max_length=settings.max_filter_list_length
    )
    domain_scope: Literal["direct", "descendants"] = "direct"
    include_enterprise_shared: bool | None = None
    include_unassigned: bool | None = None
    domain_id: PositiveEntityId | None = None
    bucket: Literal["enterprise_shared", "unassigned"] | None = None
    page: int = Field(default=1, ge=1)
    page_size: int = Field(default=25, ge=1, le=100)
    sort_by: Literal["display_name", "id"] = "display_name"
    sort_order: Literal["asc", "desc"] = "asc"
    source_system_ids: list[PositiveEntityId] | None = Field(
        default=None, min_length=1, max_length=100
    )
    source_unassigned: bool = False

    @model_validator(mode="after")
    def validate_scope(self) -> Self:
        # A record page may target one domain or special bucket, never both.
        if self.domain_id is not None and self.bucket is not None:
            raise ValueError("Choose either domain_id or bucket, not both")
        if self.domain_ids is not None and len(set(self.domain_ids)) != len(
            self.domain_ids
        ):
            raise ValueError("domain_ids must be distinct")
        return self


class ExplainMaturityRecordInput(MaturityInput):
    kpi_key: KpiKey
    entity_id: PositiveEntityId
    offset: int = Field(default=0, ge=0)
    limit: int = Field(default=25, ge=1, le=100)


class GetGovernanceContextInput(MaturityInput):
    entity_type: MaturityEntityType
    entity_id: PositiveEntityId
    sections: list[ContextSectionName] | None = Field(default=None, max_length=5)
    offset: int = Field(default=0, ge=0)
    limit: int = Field(default=25, ge=1, le=100)

    @model_validator(mode="after")
    def validate_sections(self) -> Self:
        # Reject invalid entity/section combinations before database evaluation begins.
        if self.sections is not None:
            if len(set(self.sections)) != len(self.sections):
                raise ValueError("sections must be distinct")
            if set(self.sections) - _CONTEXT_SECTIONS[self.entity_type]:
                raise ValueError(
                    "One or more sections are unsupported for this entity type"
                )
        return self


class MaturityRecord(BaseModel):
    id: int
    entity_type: MaturityEntityType
    display_name: str
    status: str
    url: str
    attribution: Attribution
    matches_numerator: bool
    reason_code: str | None
    reason: str | None
    context: str | None


class MaturityRecordsResponse(BaseModel):
    definition: KPIDefinition
    population: Literal["numerator", "denominator"]
    applied_scope: AttributionScope
    metric: Metric
    matching_total: int
    page: int
    page_size: int
    sort_by: Literal["display_name", "id"]
    sort_order: Literal["asc", "desc"]
    records: list[MaturityRecord]
    evaluation: EvaluationMetadata
    limitations: list[str]
    source_system_ids: list[int] | None = None
    source_unassigned: bool = False


class MaturityOverviewResponse(BaseModel):
    overview: Overview
    limitations: list[str]


class MaturityExplanationResponse(BaseModel):
    explanation: RecordExplanation
    limitations: list[str]


class MaturityGovernanceContextResponse(BaseModel):
    context: GovernanceContext
    limitations: list[str]
