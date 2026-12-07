"""Small, validated contracts for server-owned assistant investigations."""

from datetime import datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

from app.data_management_maturity.definitions import KpiKey
from app.data_management_maturity.metric_catalogue import MetricId
from app.data_management_maturity.metric_measurement import SharedMetricRecordPage
from app.data_management_maturity.schemas import DrilldownPage


class InvestigationScope(BaseModel):
    """Keep explicit intent separate from the page that suggested a default."""

    model_config = ConfigDict(extra="forbid")
    domain_ids: list[int] | None = Field(default=None, max_length=100)
    domain_scope: Literal["direct", "descendants"] = "direct"
    include_enterprise_shared: bool | None = None
    include_unassigned: bool | None = None


class AssistantPageContext(BaseModel):
    """A page suggests a starting scope without changing established user intent."""

    model_config = ConfigDict(extra="forbid")
    origin: Literal["maturity", "catalogue", "use_case"]
    scope: InvestigationScope | None = None
    metric_id: MetricId | None = None


class SelectedEntity(BaseModel):
    entity_type: Literal[
        "data_product", "use_case", "data_asset", "critical_data_element"
    ]
    entity_id: int = Field(gt=0)


class InvestigationContext(BaseModel):
    """Carry only references and typed selectors between provider turns."""

    model_config = ConfigDict(extra="forbid")
    explicit_scope: InvestigationScope | None = None
    page_context: InvestigationScope | None = None
    page_origin: Literal["maturity", "catalogue", "use_case"] | None = None
    page_metric_id: MetricId | None = None
    selected_metric_id: MetricId | None = None
    definition_version: str | None = None
    selected_entity: SelectedEntity | None = None
    active_finding_set: str | None = None
    evidence_refs: list[str] = Field(default_factory=list, max_length=32)
    continuation_state: dict[str, int] = Field(default_factory=dict)
    observed_at: datetime | None = None
    expires_at: datetime | None = None


class FindingDescriptor(BaseModel):
    """Allow only the checked maturity record query and its stable page order."""

    model_config = ConfigDict(extra="forbid")
    kind: Literal["maturity_records"] = "maturity_records"
    kpi_key: KpiKey
    population: Literal["numerator", "denominator"]
    domain_ids: list[int] | None = None
    domain_scope: Literal["direct", "descendants"] = "direct"
    include_enterprise_shared: bool = False
    include_unassigned: bool = False
    domain_id: int | None = None
    bucket: Literal["enterprise_shared", "unassigned"] | None = None
    page_size: int = Field(ge=1, le=5)
    sort_by: Literal["display_name", "id"] = "display_name"
    sort_order: Literal["asc", "desc"] = "asc"
    source_system_ids: list[int] | None = None
    source_unassigned: bool = False


class SharedMetricFindingDescriptor(BaseModel):
    """Replay one checked shared-metric numerator page with its original filters."""

    model_config = ConfigDict(extra="forbid")
    kind: Literal["shared_metric_records"] = "shared_metric_records"
    metric_id: MetricId
    domain_ids: list[int] | None = None
    include_enterprise_shared: bool
    include_unassigned: bool
    page_size: int = Field(ge=1, le=5)


class EvidenceEnvelope(BaseModel):
    evidence_id: str
    source_capability: str
    observed_at: datetime
    expires_at: datetime
    payload: dict[str, object]
    summary: str


class InvestigationView(BaseModel):
    context: InvestigationContext
    revision: int


class ContinuationPage(BaseModel):
    page: DrilldownPage | SharedMetricRecordPage
    continuation_ref: str | None
    evidence_id: str | None = None
    notice: str = (
        "This is a fresh live query; records may have changed since the previous page."
    )


class NumericClaim(BaseModel):
    """Only exact stored operands may enter deterministic comparison text."""

    evidence_id: str
    right_evidence_id: str | None = None
    left_key: Literal["numerator", "denominator", "percentage"] | str
    right_key: Literal["numerator", "denominator", "percentage"] | str
    operator: Literal["gt", "gte", "eq", "lte", "lt"]
