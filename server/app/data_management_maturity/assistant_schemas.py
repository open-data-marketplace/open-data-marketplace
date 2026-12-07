"""Bounded browser conversation and server-owned analytical response contracts."""

from typing import Annotated, Literal, Self
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, StringConstraints, model_validator

from app.mcp.data_quality_insights import DataQualityInsightPage
from app.mcp.value_insights import (
    FindUnusedDataProductsResponse,
    FindUseCasesWithoutBusinessValueResponse,
)

from .advanced_schemas import (
    BriefingResponse,
    ContractDiagnosticsResponse,
    OverlapResponse,
    ResponsibilitiesResponse,
    SourcesResponse,
)
from .definitions import KPIDefinition
from .metric_measurement import SharedMetricResult
from .schemas import (
    DrilldownPage,
    EvaluationMetadata,
    GovernanceContext,
    Overview,
    RecordExplanation,
    ResolvedFilters,
)

Question = Annotated[
    str, StringConstraints(strip_whitespace=True, min_length=1, max_length=4000)
]
Answer = Annotated[
    str, StringConstraints(strip_whitespace=True, min_length=1, max_length=20000)
]
DomainId = Annotated[int, Field(strict=True, gt=0, le=2_147_483_647)]


class AssistantContract(BaseModel):
    """Reject extra browser/model fields rather than treating them as authority."""

    model_config = ConfigDict(extra="forbid")


class MaturityAssistantScope(AssistantContract):
    domain_ids: list[DomainId] | None = Field(
        default=None, min_length=1, max_length=100
    )
    domain_scope: Literal["direct", "descendants"] = "direct"
    include_enterprise_shared: bool | None = None
    include_unassigned: bool | None = None


class AssistantHistory(AssistantContract):
    question: Question
    answer: Answer


class MaturityAssistantRequest(AssistantContract):
    message: Question
    conversation_id: UUID | None = None
    history: list[AssistantHistory] = Field(default_factory=list, max_length=10)
    scope: MaturityAssistantScope

    @model_validator(mode="after")
    def bounded_history(self) -> Self:
        """Bound the complete browser context; it is never evidence or identity."""
        if (
            sum(len(turn.question) + len(turn.answer) for turn in self.history)
            + len(self.message)
            > 20000
        ):
            raise ValueError("Conversation context exceeds 20000 characters")
        return self


class DefinitionsBlock(AssistantContract):
    kind: Literal["definitions"] = "definitions"
    data: list[KPIDefinition]


class SharedMetricBlock(AssistantContract):
    kind: Literal["shared_metric"] = "shared_metric"
    data: SharedMetricResult
    evidence_id: str | None = None


class OverviewBlock(AssistantContract):
    kind: Literal["overview"] = "overview"
    data: Overview


class RecordsBlock(AssistantContract):
    kind: Literal["records"] = "records"
    data: DrilldownPage
    evidence_id: str | None = None
    continuation_ref: str | None = None


class ExplanationBlock(AssistantContract):
    kind: Literal["explanation"] = "explanation"
    data: RecordExplanation
    evidence_id: str | None = None


class ContextBlock(AssistantContract):
    kind: Literal["context"] = "context"
    data: GovernanceContext


class OverlapBlock(AssistantContract):
    kind: Literal["overlap"] = "overlap"
    data: OverlapResponse


class SourcesBlock(AssistantContract):
    kind: Literal["sources"] = "sources"
    data: SourcesResponse


class ContractDiagnosticsBlock(AssistantContract):
    kind: Literal["contract_diagnostics"] = "contract_diagnostics"
    data: ContractDiagnosticsResponse


class ResponsibilitiesBlock(AssistantContract):
    kind: Literal["responsibilities"] = "responsibilities"
    data: ResponsibilitiesResponse
    evidence_id: str | None = None


class BriefingBlock(AssistantContract):
    kind: Literal["briefing"] = "briefing"
    data: BriefingResponse


class QualityInsightsBlock(AssistantContract):
    kind: Literal["quality_insights"] = "quality_insights"
    tool_name: Literal[
        "get_cdes_without_quality_checks",
        "get_data_products_without_quality_coverage",
        "get_data_products_with_low_quality",
        "get_source_systems_without_quality_checks",
        "get_use_cases_at_quality_risk",
    ]
    data: DataQualityInsightPage


class ConsumptionInsightsBlock(AssistantContract):
    kind: Literal["consumption_insights"] = "consumption_insights"
    data: FindUnusedDataProductsResponse


class BusinessValueInsightsBlock(AssistantContract):
    kind: Literal["business_value_insights"] = "business_value_insights"
    data: FindUseCasesWithoutBusinessValueResponse


MaturityAssistantBlock = Annotated[
    DefinitionsBlock
    | SharedMetricBlock
    | OverviewBlock
    | RecordsBlock
    | ExplanationBlock
    | ContextBlock
    | OverlapBlock
    | SourcesBlock
    | ContractDiagnosticsBlock
    | ResponsibilitiesBlock
    | BriefingBlock
    | QualityInsightsBlock
    | ConsumptionInsightsBlock
    | BusinessValueInsightsBlock,
    Field(discriminator="kind"),
]


class MaturityAssistantResponse(AssistantContract):
    conversation_id: UUID
    message_id: UUID
    answer: Answer
    needs_clarification: bool
    suggested_questions: list[Question] = Field(max_length=3)
    blocks: list[MaturityAssistantBlock] = Field(max_length=8)
    applied_scope: ResolvedFilters
    evaluation: EvaluationMetadata
    limitations: list[str]
    status: Literal["completed", "partial"] = "completed"
    support_reference: str | None = None


class ModelAnswer(AssistantContract):
    """The model selects evidence receipts, never supplies cards or record links."""

    answer: Answer
    needs_clarification: bool
    suggested_questions: list[
        Annotated[str, StringConstraints(min_length=1, max_length=200)]
    ] = Field(max_length=3)
    evidence_refs: list[
        Annotated[str, StringConstraints(pattern=r"^evidence-[1-8]$")]
    ] = Field(max_length=8)
