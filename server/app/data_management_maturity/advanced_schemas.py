"""Bounded analytical contracts shared by HTTP, MCP and native assistant tools."""

from typing import Annotated, Literal, Self

from pydantic import BaseModel, ConfigDict, Field, model_validator

from .definitions import KPIDefinition, KpiKey
from .schemas import (
    AnalysisEvidence,
    Attribution,
    EntitySummary,
    EvaluationMetadata,
    GovernanceEntityType,
    Metric,
    Overview,
    ResolvedFilters,
)

Identifier = Annotated[int, Field(strict=True, gt=0, le=2_147_483_647)]
AssetGap = Literal[
    "data_assets_without_description", "data_assets_without_effective_data_owner"
]
PRODUCT_GAPS = (
    "data_products_without_consuming_use_cases",
    "data_products_without_business_terms",
)
ASSET_GAPS = (
    "data_assets_without_description",
    "data_assets_without_effective_data_owner",
)
CategoryCode = Literal[
    "no_contract_associations",
    "future_contract",
    "expired_contract",
    "pending_product_approval",
    "rejected_evidence",
    "proposed_contract",
    "inactive_consuming_use_case",
]


class AnalysisRequest(BaseModel):
    """Keep analytical selection explicit and reject unsupported historical filters."""

    model_config = ConfigDict(extra="forbid")
    domain_ids: list[Identifier] | None = Field(
        default=None, min_length=1, max_length=100
    )
    domain_scope: Literal["direct", "descendants"] = "direct"
    include_enterprise_shared: bool | None = None
    include_unassigned: bool | None = None


class PagedRequest(AnalysisRequest):
    page: int = Field(default=1, ge=1, le=10000)
    page_size: int = Field(default=10, ge=1, le=100)
    sort_order: Literal["asc", "desc"] = "desc"


class OverlapRequest(PagedRequest):
    entity_type: Literal["data_product", "data_asset"]
    kpi_keys: list[KpiKey] = Field(min_length=2, max_length=2)
    match_mode: Literal["all_of", "any_of"] = "all_of"
    sort_by: Literal["display_name", "id"] = "display_name"

    @model_validator(mode="after")
    def compatible_gaps(self) -> Self:
        """Only registered, compatible gap indicators define an overlap."""
        expected = PRODUCT_GAPS if self.entity_type == "data_product" else ASSET_GAPS
        if len(set(self.kpi_keys)) != 2 or set(self.kpi_keys) != set(expected):
            raise ValueError(
                "Select two distinct compatible gap indicators for the entity type"
            )
        return self


class SourcesRequest(PagedRequest):
    source_system_ids: list[Identifier] | None = Field(
        default=None, min_length=1, max_length=100
    )
    source_unassigned: bool = False
    kpi_keys: list[AssetGap] = Field(default_factory=lambda: list(ASSET_GAPS))
    sort_by: Literal["missing_description", "missing_owner", "both"] = (
        "missing_description"
    )
    sort_metric: Literal["count", "percentage"] = "count"

    @model_validator(mode="after")
    def source_selection(self) -> Self:
        """The explicit no-Source bucket never masquerades as a Source System ID."""
        if self.source_system_ids and self.source_unassigned:
            raise ValueError(
                "Select Source System IDs or the unassigned Source bucket, not both"
            )
        if (
            not self.kpi_keys
            or len(self.kpi_keys) > 2
            or len(set(self.kpi_keys)) != len(self.kpi_keys)
        ):
            raise ValueError("Select one or two distinct Asset gap indicators")
        supported_sort = {
            "missing_description": "data_assets_without_description",
            "missing_owner": "data_assets_without_effective_data_owner",
        }
        if self.sort_by == "both" and len(self.kpi_keys) != 2:
            raise ValueError("Sorting by both gaps requires both Asset indicators")
        if (
            self.sort_by in supported_sort
            and supported_sort[self.sort_by] not in self.kpi_keys
        ):
            if "sort_by" in self.model_fields_set:
                raise ValueError("Sorting requires a selected Asset indicator")
            self.sort_by = (
                "missing_description"
                if "data_assets_without_description" in self.kpi_keys
                else "missing_owner"
            )
        return self


class ContractDiagnosticsRequest(PagedRequest):
    category: CategoryCode | None = None
    sort_by: Literal["display_name", "id"] = "display_name"
    evidence_limit: int = Field(default=3, ge=1, le=5)


class EntityReference(BaseModel):
    model_config = ConfigDict(extra="forbid")
    entity_type: GovernanceEntityType
    entity_id: Identifier


class ResponsibilitiesRequest(AnalysisRequest):
    entities: list[EntityReference] = Field(min_length=1, max_length=20)

    @model_validator(mode="after")
    def distinct_entities(self) -> Self:
        """A bounded batch represents findings, not an unrestricted people lookup."""
        identities = {(item.entity_type, item.entity_id) for item in self.entities}
        if len(identities) != len(self.entities):
            raise ValueError("Entity references must be distinct")
        return self


class BriefingRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    domain_id: Identifier
    domain_scope: Literal["direct", "descendants"] = "direct"
    kpi_keys: list[KpiKey] | None = Field(default=None, min_length=1, max_length=6)
    example_limit: int = Field(default=3, ge=1, le=5)


class AnalysisEnvelope(BaseModel):
    applied_scope: ResolvedFilters
    evaluation: EvaluationMetadata
    definitions: list[KPIDefinition]
    limitations: list[str]


class ResultPagination(BaseModel):
    page: int
    page_size: int
    returned: int
    total: int
    has_more: bool
    complete: bool


class GapRecord(BaseModel):
    entity: EntitySummary
    attribution: Attribution
    matched_kpi_keys: list[KpiKey]
    reason_codes: list[str]


class OverlapResponse(AnalysisEnvelope):
    request: OverlapRequest
    eligible_total: int
    matching_total: int
    percentage: float | None
    percentage_status: Literal["available", "not_applicable"]
    indicators: list[Metric]
    records: list[GapRecord]
    pagination: ResultPagination


class GapCounts(BaseModel):
    eligible_total: int
    missing_description: Metric | None
    missing_owner: Metric | None
    both_total: int | None
    both_percentage: float | None
    percentage_status: Literal["available", "not_applicable"]


class SourceRow(GapCounts):
    source_system_id: int | None
    name: str
    canonical_url: str | None
    attribution: Attribution
    source_unassigned: bool


class SourcesResponse(AnalysisEnvelope):
    request: SourcesRequest
    totals: GapCounts
    source_total: int
    rows: list[SourceRow]
    pagination: ResultPagination


class ContractCategory(BaseModel):
    code: CategoryCode
    definition: str
    product_total: int


class ContractFinding(BaseModel):
    record: GapRecord
    categories: list[CategoryCode]
    evidence: list[AnalysisEvidence]
    evidence_total: int
    evidence_truncated: bool


class ContractDiagnosticsResponse(AnalysisEnvelope):
    request: ContractDiagnosticsRequest
    eligible_total: int
    uncovered_total: int
    categories_non_additive: Literal[True] = True
    categories: list[ContractCategory]
    records: list[ContractFinding]
    pagination: ResultPagination


class PersonReference(BaseModel):
    id: int
    display_name: str
    is_disabled: bool


class ResponsibilityAssignment(BaseModel):
    role: Literal[
        "data_owner",
        "data_product_owner",
        "data_domain_owner",
        "lead_data_steward",
        "data_steward",
        "application_owner",
        "data_custodian",
        "use_case_owner",
        "cde_steward",
    ]
    person: PersonReference
    assignment_scope: str
    origin: Literal["direct", "inherited", "related"]
    source_entity_type: str
    source_entity_id: int
    accountability: Literal["established", "supporting"]


class ResponsibilityContext(BaseModel):
    entity: EntitySummary
    attribution: Attribution
    ownership_status: Literal["assigned", "missing", "conflicting", "not_applicable"]
    assignments: list[ResponsibilityAssignment]
    missing_roles: list[str]
    assignment_total: int
    assignments_truncated: bool


class ResponsibilitiesResponse(AnalysisEnvelope):
    request: ResponsibilitiesRequest
    entity_total: int
    assignment_total: int
    records: list[ResponsibilityContext]


class BriefingResponse(AnalysisEnvelope):
    request: BriefingRequest
    domain_id: int
    domain_name: str
    overview: Overview
    overlaps: list[OverlapResponse]
    sources: SourcesResponse | None
    contract_diagnostics: ContractDiagnosticsResponse | None
    responsibilities: ResponsibilitiesResponse | None
    representative_findings: list[GapRecord]
    example_selection: str
    suggested_discussion_questions: list[str]
    section_availability: dict[str, Literal["available", "not_selected", "unavailable"]]
    section_errors: dict[str, str] = Field(default_factory=dict)
