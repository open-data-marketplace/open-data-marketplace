import type { DefinitionsBlock } from './definitions_block'
import type { SharedMetricBlock } from './shared_metric_block'
import type { OverviewBlock } from './overview_block'
import type { RecordsBlock } from './records_block'
import type { ExplanationBlock } from './explanation_block'
import type { ContextBlock } from './context_block'
import type { OverlapBlock } from './overlap_block'
import type { SourcesBlock } from './sources_block'
import type { ContractDiagnosticsBlock } from './contract_diagnostics_block'
import type { ResponsibilitiesBlock } from './responsibilities_block'
import type { BriefingBlock } from './briefing_block'
import type { QualityInsightsBlock } from './quality_insights_block'
import type { ConsumptionInsightsBlock } from './consumption_insights_block'
import type { BusinessValueInsightsBlock } from './business_value_insights_block'
import type { ResolvedFilters } from './resolved_filters'
import type { EvaluationMetadata } from './evaluation_metadata'

export interface MaturityAssistantResponse {
  conversation_id: string
  message_id: string
  answer: string
  needs_clarification: boolean
  suggested_questions: string[]
  blocks: (DefinitionsBlock | SharedMetricBlock | OverviewBlock | RecordsBlock | ExplanationBlock | ContextBlock | OverlapBlock | SourcesBlock | ContractDiagnosticsBlock | ResponsibilitiesBlock | BriefingBlock | QualityInsightsBlock | ConsumptionInsightsBlock | BusinessValueInsightsBlock)[]
  applied_scope: ResolvedFilters
  evaluation: EvaluationMetadata
  limitations: string[]
  status?: "completed" | "partial"
  support_reference?: string | null
}
