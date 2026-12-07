from datetime import date, datetime
from decimal import Decimal
from typing import Annotated, Literal

from pydantic import (
    AfterValidator,
    BaseModel,
    ConfigDict,
    Field,
    HttpUrl,
    JsonValue,
    TypeAdapter,
    ValidationError,
    model_validator,
)

from app.assets.schemas import AssetRead
from app.data_quality.model import (
    DataQualityCheckSeverity,
    DataQualityCheckStatus,
    DataQualityExecutionKind,
    DataQualityExecutionStatus,
    DataQualityRagStatus,
    DataQualityRecordStatus,
    DataQualityResultOutcome,
)

HTTP_URL = TypeAdapter(HttpUrl)


def browser_link(value: str | None) -> str | None:
    # Provider and legacy links may remain stored as evidence. Only HTTP(S) links reach the browser.
    if value is None:
        return None
    try:
        HTTP_URL.validate_python(value)
    except ValidationError:
        return None
    return value


BrowserLink = Annotated[str | None, AfterValidator(browser_link)]

DataQualityCheckSort = Literal[
    "name",
    "created_at",
    "updated_at",
    "severity",
    "status",
    "outcome",
    "last_execution_at",
    "asset",
    "domain",
]


class CheckFields(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    name: str = Field(min_length=1, max_length=255)
    description: str | None = None
    check_type: str | None = Field(default=None, max_length=100)
    provider: str = Field(default="soda", min_length=1, max_length=50)
    external_instance: str | None = Field(default=None, min_length=1, max_length=255)
    external_check_id: str | None = Field(default=None, min_length=1, max_length=255)
    external_url: str | None = Field(default=None, max_length=2048)
    definition: str | None = None
    severity: DataQualityCheckSeverity = "medium"
    weight: Decimal = Field(
        default=Decimal("1.00"), gt=0, max_digits=6, decimal_places=2
    )
    status: DataQualityCheckStatus = "active"
    freshness_interval_hours: int | None = Field(default=None, gt=0, le=87600)


class DataQualityCheckCreate(CheckFields):
    asset_id: int = Field(gt=0)


class DataQualityCheckUpdate(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    name: str | None = Field(default=None, min_length=1, max_length=255)
    description: str | None = None
    check_type: str | None = Field(default=None, max_length=100)
    provider: str | None = Field(default=None, min_length=1, max_length=50)
    external_instance: str | None = Field(default=None, min_length=1, max_length=255)
    external_check_id: str | None = Field(default=None, min_length=1, max_length=255)
    external_url: str | None = Field(default=None, max_length=2048)
    definition: str | None = None
    severity: DataQualityCheckSeverity | None = None
    weight: Decimal | None = Field(default=None, gt=0, max_digits=6, decimal_places=2)
    status: DataQualityCheckStatus | None = None
    freshness_interval_hours: int | None = Field(default=None, gt=0, le=87600)

    @model_validator(mode="after")
    def require_changes(self) -> "DataQualityCheckUpdate":
        if not self.model_fields_set:
            raise ValueError("At least one check field must be supplied")
        for field in ("name", "provider", "severity", "weight", "status"):
            if field in self.model_fields_set and getattr(self, field) is None:
                raise ValueError(f"{field} cannot be null")
        return self


class AssetReference(BaseModel):
    id: int
    name: str
    asset_type_id: int
    asset_type_name: str
    asset_type_code: str | None = None
    source_system_id: int | None
    source_system_name: str | None = None
    data_domain_id: int | None = None
    data_domain_name: str | None = None


class DataQualityResultRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    check_id: int
    execution_id: int
    outcome: DataQualityResultOutcome
    record_status: DataQualityRecordStatus
    measured_value: Decimal | None
    measured_value_json: JsonValue | None
    threshold_json: JsonValue | None
    message: str | None
    executed_at: datetime
    external_result_id: str | None = None
    data_timestamp: datetime | None = None
    measured_unit: str | None = None
    created_at: datetime
    execution_reference: str | None = None
    execution_status: DataQualityExecutionStatus | None = None


class DataQualityResultPage(BaseModel):
    items: list[DataQualityResultRead]
    total: int
    offset: int
    limit: int


class DataQualityCheckRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    asset_id: int
    name: str
    description: str | None
    check_type: str | None
    provider: str
    external_instance: str | None
    external_check_id: str | None
    external_url: BrowserLink
    definition: str | None
    severity: DataQualityCheckSeverity
    weight: Decimal
    status: DataQualityCheckStatus
    freshness_interval_hours: int | None
    created_at: datetime
    updated_at: datetime
    asset: AssetReference | None = None
    latest_result: DataQualityResultRead | None = None
    current_outcome: (
        Literal["pass", "warn", "fail", "error", "not_evaluated"] | None
    ) = None
    score: Decimal | None = None
    asset_qualified_name: str | None = None


class DataQualityCheckSummary(BaseModel):
    active_checks: int = 0
    passed_checks: int = 0
    warned_checks: int = 0
    failed_checks: int = 0
    error_checks: int = 0
    missing_checks: int = 0


class DataQualityCheckPage(BaseModel):
    items: list[DataQualityCheckRead]
    total: int
    offset: int
    limit: int
    summary: DataQualityCheckSummary = Field(default_factory=DataQualityCheckSummary)
    check_types: list[str] = Field(default_factory=list)


class DataQualityDatasetRead(BaseModel):
    """One canonical physical Table and its configured quality evidence."""

    id: int
    name: str
    qualified_name: str | None
    source_system_id: int | None
    source_system_name: str | None
    data_domain_id: int | None
    data_domain_name: str | None
    owner_id: int | None
    owner_name: str | None
    total_checks: int
    passed_checks: int
    warned_checks: int
    failed_checks: int
    error_checks: int
    missing_checks: int
    quality_status: Literal["healthy", "needs_attention", "critical", "not_assessed"]
    last_scan_at: datetime | None
    last_scan_status: (
        Literal[
            "completed",
            "failed",
            "cancelled",
            "running",
            "partially_succeeded",
            "queued",
        ]
        | None
    )


class DataQualityDatasetSummary(BaseModel):
    """Counts over the complete filtered inventory, not the current page."""

    datasets_with_checks: int = 0
    healthy: int = 0
    needs_attention: int = 0
    critical: int = 0
    not_assessed: int = 0


class DataQualityDatasetPage(BaseModel):
    items: list[DataQualityDatasetRead]
    total: int
    offset: int
    limit: int
    summary: DataQualityDatasetSummary


class DataQualityDatasetOwner(BaseModel):
    """A Table's explicitly assigned Data Owner's safe catalogue identity."""

    id: int
    name: str


class DataQualityDatasetOwnerPage(BaseModel):
    items: list[DataQualityDatasetOwner]
    total: int
    offset: int
    limit: int


class DataQualityCheckTrend(BaseModel):
    check_id: int
    points: list[DataQualityResultRead]


class DataQualityCheckTrends(BaseModel):
    days: int
    items: list[DataQualityCheckTrend]


class DataQualityResultInput(BaseModel):
    model_config = ConfigDict(extra="forbid")

    check_id: int = Field(gt=0)
    outcome: DataQualityResultOutcome
    measured_value: Decimal | None = Field(
        default=None, max_digits=20, decimal_places=6
    )
    measured_value_json: JsonValue | None = None
    threshold_json: JsonValue | None = None
    message: str | None = None
    executed_at: datetime | None = None
    external_result_id: str | None = Field(default=None, min_length=1, max_length=255)
    provider_outcome: str | None = Field(default=None, max_length=100)
    data_timestamp: datetime | None = None
    measured_unit: str | None = Field(default=None, max_length=100)
    definition_snapshot: str | None = None
    scope_snapshot_json: dict[str, JsonValue] | None = None
    mapping_snapshot_json: dict[str, JsonValue] | None = None
    provider_metadata_json: dict[str, JsonValue] | None = None


class DataQualityExecutionCreate(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    provider: str = Field(default="soda", min_length=1, max_length=50)
    external_instance: str | None = Field(default=None, min_length=1, max_length=255)
    external_execution_id: str | None = Field(
        default=None, min_length=1, max_length=255
    )
    execution_status: DataQualityExecutionStatus = "completed"
    started_at: datetime
    completed_at: datetime | None = None
    error_message: str | None = None
    execution_kind: DataQualityExecutionKind = "unspecified"
    provider_status: str | None = Field(default=None, max_length=100)
    results: list[DataQualityResultInput] = Field(min_length=1, max_length=1000)

    @model_validator(mode="after")
    def unique_check_results(self) -> "DataQualityExecutionCreate":
        check_ids = [result.check_id for result in self.results]
        if len(check_ids) != len(set(check_ids)):
            raise ValueError("An execution can contain only one result per check")
        return self


class DataQualityExecutionUpdate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    execution_status: DataQualityExecutionStatus | None = None
    completed_at: datetime | None = None
    error_message: str | None = None

    @model_validator(mode="after")
    def require_changes(self) -> "DataQualityExecutionUpdate":
        if not self.model_fields_set:
            raise ValueError("At least one execution field must be supplied")
        if (
            "execution_status" in self.model_fields_set
            and self.execution_status is None
        ):
            raise ValueError("execution_status cannot be null")
        return self


class DataQualityExecutionRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    provider: str
    external_instance: str | None
    external_execution_id: str | None
    execution_status: DataQualityExecutionStatus
    execution_kind: DataQualityExecutionKind = "unspecified"
    started_at: datetime
    completed_at: datetime | None
    error_message: str | None
    created_at: datetime
    results: list[DataQualityResultRead] = Field(default_factory=list)
    total_checks: int = 0
    passed_checks: int = 0
    warned_checks: int = 0
    failed_checks: int = 0
    error_checks: int = 0


class DataQualityExecutionPage(BaseModel):
    items: list[DataQualityExecutionRead]
    total: int
    offset: int
    limit: int


class DataQualityAssessmentRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    asset_id: int
    score: Decimal | None
    coverage: Decimal
    rag_status: DataQualityRagStatus
    total_checks: int
    passed_checks: int
    warned_checks: int
    failed_checks: int
    error_checks: int
    missing_checks: int
    record_status: DataQualityRecordStatus
    policy_version: str
    assessed_at: datetime
    created_at: datetime


class DataQualityAssessmentPage(BaseModel):
    items: list[DataQualityAssessmentRead]
    total: int
    offset: int
    limit: int


class DataQualityAssetSummary(BaseModel):
    asset: AssetReference
    assessment: DataQualityAssessmentRead | None
    latest_execution_at: datetime | None
    checks: list[DataQualityCheckRead]
    check_count: int


class DataQualityProductAsset(BaseModel):
    asset: AssetReference
    score: Decimal | None = Field(
        description="Current Asset score, including scores whose coverage is insufficient for a known RAG status."
    )
    rag_status: DataQualityRagStatus
    coverage: Decimal | None = Field(
        description="The Asset's current evidence coverage, or null when it has no assessment."
    )
    critical_failure: bool
    total_checks: int
    passed_checks: int
    warned_checks: int
    failed_checks: int
    error_checks: int
    missing_checks: int
    assessed_at: datetime | None
    latest_execution_at: datetime | None


class DataQualityProductAssessment(BaseModel):
    product_id: int
    score: Decimal | None
    rag_status: DataQualityRagStatus
    coverage: Decimal = Field(
        description="Mean per-Asset evidence coverage; Assets without an assessment contribute zero."
    )
    asset_coverage: Decimal = Field(
        description="Percent of associated Assets with a valid current numeric assessment."
    )
    total_assets: int
    assets_with_valid_assessments: int = Field(
        description="Assets with a numeric current score and a known RAG status."
    )
    assets_without_assessments: int = Field(
        description="Assets without a current assessment snapshot."
    )
    assets_with_unknown_assessments: int = Field(
        description="Assets with a current snapshot but no valid numeric score or known RAG status."
    )
    total_checks: int
    passed_checks: int
    warned_checks: int
    failed_checks: int
    error_checks: int
    missing_checks: int
    assessed_at: datetime | None
    assets: list[DataQualityProductAsset]
    contributing_assets: list[DataQualityProductAsset]
    unknown_assets: list[AssetReference]


class DataQualityDomainOverviewItem(BaseModel):
    domain_id: int
    domain_name: str
    description: str
    icon: str | None
    score: Decimal | None
    rag_status: DataQualityRagStatus
    coverage: Decimal
    asset_coverage: Decimal
    total_assets: int
    monitored_assets: int = 0
    assessed_assets: int
    unassessed_assets: int
    unknown_assessments: int
    total_active_checks: int
    passed_checks: int
    warned_checks: int
    failed_checks: int
    error_checks: int
    missing_checks: int
    assessed_at: datetime | None


class DataQualityDomainOverviewSummary(BaseModel):
    total_domains: int
    green_domains: int
    amber_domains: int
    red_domains: int
    unknown_domains: int


class DataQualityDomainOverviewPage(BaseModel):
    items: list[DataQualityDomainOverviewItem]
    total: int
    offset: int
    limit: int
    summary: DataQualityDomainOverviewSummary


class DataQualityOverviewItem(BaseModel):
    asset: AssetReference
    asset_record: AssetRead
    score: Decimal | None
    rag_status: DataQualityRagStatus
    coverage: Decimal | None
    assessed_at: datetime | None
    total_checks: int
    active_checks: int
    evaluated_checks: int
    passed_checks: int
    warned_checks: int
    failed_checks: int
    error_checks: int
    last_execution_at: datetime | None


class DataQualityOverviewSummary(BaseModel):
    total_assets: int
    monitored_assets: int
    assessed_assets: int
    unassessed_assets: int
    total_active_checks: int
    green_assets: int
    amber_assets: int
    red_assets: int
    unknown_assets: int
    average_score: Decimal | None
    average_coverage: Decimal | None


class DataQualityTrendPoint(BaseModel):
    date: date
    average_score: Decimal | None
    assessed_assets: int
    total_assets: int
    coverage: Decimal
    rag_status: DataQualityRagStatus | None = None
    assessed_at: datetime | None = None


class DataQualityOutcomePoint(BaseModel):
    """Actual daily observations, without carrying evidence across missing days."""

    date: date
    passed_checks: int = 0
    warned_checks: int = 0
    failed_checks: int = 0
    error_checks: int = 0
    missing_checks: int = 0


class DataQualityTrend(BaseModel):
    points: list[DataQualityTrendPoint]
    outcomes: list[DataQualityOutcomePoint] = Field(default_factory=list)


class DataQualityScoreSummary(BaseModel):
    """Shared presentation contract for derived quality, without persisted identities."""

    model_config = ConfigDict(from_attributes=True)
    score: Decimal | None
    coverage: Decimal
    rag_status: DataQualityRagStatus
    total_checks: int
    passed_checks: int
    warned_checks: int
    failed_checks: int
    error_checks: int
    missing_checks: int
    latest_execution_at: datetime | None
    critical_failure: bool


class DataQualityAssetContribution(BaseModel):
    asset_id: int
    name: str
    asset_type_name: str
    quality: DataQualityScoreSummary


class DataQualityScoreCheck(BaseModel):
    id: int
    name: str
    outcome: Literal["fail", "warn", "error", "pass", "not_evaluated"]
    weight: Decimal
    severity: DataQualityCheckSeverity
    result: DataQualityResultRead | None


class DataQualityScoreDetails(DataQualityScoreSummary):
    """Bounded direct evidence explaining the inventory's current scoring policy."""

    asset: AssetReference
    scope: Literal["direct"] = "direct"
    checks: list[DataQualityScoreCheck]
    offset: int
    limit: int


class DataQualityAssetAggregate(DataQualityScoreSummary):
    asset_id: int
    aggregation_type: Literal["direct", "aggregated"]
    direct: DataQualityScoreSummary
    descendant_assets: int
    contributing_assets: int
    contributing_descendant_assets: int
    assets: list[DataQualityAssetContribution]
    offset: int
    limit: int


class DataQualityOverviewPage(BaseModel):
    items: list[DataQualityOverviewItem]
    total: int
    offset: int
    limit: int
    summary: DataQualityOverviewSummary


class PublicDataQualityResult(BaseModel):
    # A guest can see the outcome and when it was assessed without provider evidence.
    model_config = ConfigDict(from_attributes=True)

    id: int
    check_id: int
    outcome: DataQualityResultOutcome
    record_status: DataQualityRecordStatus
    executed_at: datetime


class PublicDataQualityCheck(BaseModel):
    # Keep check identity and score separate from the connector and its rule definition.
    model_config = ConfigDict(from_attributes=True)

    id: int
    asset_id: int
    name: str
    check_type: str | None
    severity: DataQualityCheckSeverity
    status: DataQualityCheckStatus
    asset: AssetReference | None
    latest_result: PublicDataQualityResult | None
    current_outcome: Literal["pass", "warn", "fail", "error", "not_evaluated"] | None
    score: Decimal | None


class PublicDataQualityExecution(BaseModel):
    # Publish only the aggregate outcome of an execution and its result statuses.
    model_config = ConfigDict(from_attributes=True)

    id: int
    execution_status: DataQualityExecutionStatus
    started_at: datetime
    completed_at: datetime | None
    total_checks: int
    passed_checks: int
    warned_checks: int
    failed_checks: int
    error_checks: int
    results: list[PublicDataQualityResult]


class PublicDataQualityResultPage(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    items: list[PublicDataQualityResult]
    total: int
    offset: int
    limit: int


class PublicDataQualityCheckPage(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    items: list[PublicDataQualityCheck]
    total: int
    offset: int
    limit: int
    summary: DataQualityCheckSummary
    check_types: list[str]


class PublicDataQualityExecutionPage(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    items: list[PublicDataQualityExecution]
    total: int
    offset: int
    limit: int


class PublicDataQualityCheckTrend(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    check_id: int
    points: list[PublicDataQualityResult]


class PublicDataQualityCheckTrends(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    days: int
    items: list[PublicDataQualityCheckTrend]


class PublicDataQualityAssetSummary(BaseModel):
    # The Asset overview retains aggregate and check status without connector details.
    model_config = ConfigDict(from_attributes=True)

    asset: AssetReference
    assessment: DataQualityAssessmentRead | None
    latest_execution_at: datetime | None
    checks: list[PublicDataQualityCheck]
    check_count: int


class PublicDataQualityScoreCheck(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    name: str
    outcome: Literal["fail", "warn", "error", "pass", "not_evaluated"]
    weight: Decimal
    severity: DataQualityCheckSeverity
    result: PublicDataQualityResult | None


class PublicDataQualityScoreDetails(DataQualityScoreSummary):
    # Explain how the score was computed using public result status only.
    asset: AssetReference
    scope: Literal["direct"]
    checks: list[PublicDataQualityScoreCheck]
    offset: int
    limit: int
