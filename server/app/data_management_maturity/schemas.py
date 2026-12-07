"""Typed HTTP contracts for Data Management Maturity measurements."""

from datetime import date, datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, JsonValue

from app.data_management_maturity.definitions import KPIDefinition, KpiKey

PercentageStatus = Literal["available", "not_applicable"]
BucketKind = Literal["domain", "enterprise_shared", "unassigned"]
ScopeKind = Literal["summary", "domain", "enterprise_shared", "unassigned"]


class Metric(BaseModel):
    """One KPI's count-based measurement within a single applied scope."""

    kpi_key: KpiKey
    definition_version: str
    numerator: int
    denominator: int
    percentage: float | None
    percentage_status: PercentageStatus


class Attribution(BaseModel):
    """A directly attributed Data Domain or explicit special bucket."""

    kind: BucketKind
    domain_id: int | None = None
    domain_name: str | None = None
    parent_domain_id: int | None = None
    parent_domain_name: str | None = None


class DomainMetricRow(BaseModel):
    attribution: Attribution
    metrics: list[Metric]


class ResolvedFilters(BaseModel):
    requested_domain_ids: list[int]
    domain_scope: Literal["direct", "descendants"]
    resolved_domain_ids: list[int]
    include_enterprise_shared: bool
    include_unassigned: bool
    kpi_keys: list[KpiKey]


class EvaluationMetadata(BaseModel):
    mode: Literal["current_live"] = "current_live"
    evaluation_started_at: datetime
    evaluation_completed_at: datetime
    effective_contract_date: date
    effective_contract_timezone: Literal["UTC"] = "UTC"
    snapshot_isolation: Literal["REPEATABLE READ"] = "REPEATABLE READ"
    drilldown_is_fresh_evaluation: Literal[True] = True


class Overview(BaseModel):
    definitions: list[KPIDefinition]
    summary: list[Metric]
    rows: list[DomainMetricRow]
    filters: ResolvedFilters
    evaluation: EvaluationMetadata


class AttributionScope(BaseModel):
    kind: ScopeKind
    domain_id: int | None = None
    domain_name: str | None = None
    resolved_domain_ids: list[int]
    include_enterprise_shared: bool
    include_unassigned: bool
    domain_scope: Literal["direct", "descendants"]


class EntityRecord(BaseModel):
    id: int
    display_name: str
    status: str
    attribution: Attribution
    matches_numerator: bool
    reason_code: str | None = None
    reason: str | None = None
    context: str | None = None


class DrilldownPage(BaseModel):
    definition: KPIDefinition
    population: Literal["numerator", "denominator"]
    applied_scope: AttributionScope
    metric: Metric
    total: int
    page: int
    page_size: int
    records: list[EntityRecord]
    evaluation: EvaluationMetadata
    source_system_ids: list[int] | None = None
    source_unassigned: bool = False


class EntitySummary(BaseModel):
    entity_type: Literal[
        "use_case", "data_product", "data_asset", "critical_data_element"
    ]
    entity_id: int
    name: str
    status: str
    canonical_url: str


class AnalysisEvidence(BaseModel):
    kind: str
    evidence_id: int | None = None
    summary: str
    qualifies: bool | None = None
    reason_code: str | None = None
    details: dict[str, JsonValue]


class EvidencePagination(BaseModel):
    offset: int
    limit: int
    returned: int
    total: int
    has_more: bool
    complete: bool


class ExplanationReason(BaseModel):
    code: str
    message: str


class RecordExplanation(BaseModel):
    definition: KPIDefinition
    entity: EntitySummary
    authorization_scope: Literal["enterprise"]
    applied_scope: AttributionScope
    evaluation: EvaluationMetadata
    eligible: bool
    matches_numerator: bool
    reasons: list[ExplanationReason]
    evidence: list[AnalysisEvidence]
    evidence_pagination: EvidencePagination
    discovery_links: list[AnalysisEvidence] = Field(default_factory=list)
    discovery_links_pagination: EvidencePagination | None = None
    caveats: list[str]


GovernanceEntityType = Literal[
    "use_case", "data_product", "data_asset", "critical_data_element"
]
ContextSectionName = Literal[
    "business_values",
    "data_use_contracts",
    "consuming_use_cases",
    "discovery_use_cases",
    "business_terms",
    "assets",
    "source_system",
    "attribution",
    "ownership",
    "containment",
    "designation",
    "approval",
]


class ContextSection(BaseModel):
    name: ContextSectionName
    items: list[AnalysisEvidence]
    pagination: EvidencePagination


class GovernanceContext(BaseModel):
    entity: EntitySummary
    authorization_scope: Literal["enterprise"]
    applied_scope: AttributionScope
    evaluation: EvaluationMetadata
    sections: list[ContextSection]


class ErrorResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")

    detail: str
