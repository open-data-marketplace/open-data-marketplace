import type { KPIDefinition } from './kpidefinition'
import type { EntitySummary } from './entity_summary'
import type { AttributionScope } from './attribution_scope'
import type { EvaluationMetadata } from './evaluation_metadata'
import type { ExplanationReason } from './explanation_reason'
import type { AnalysisEvidence } from './analysis_evidence'
import type { EvidencePagination } from './evidence_pagination'

export interface RecordExplanation {
  definition: KPIDefinition
  entity: EntitySummary
  authorization_scope: "enterprise"
  applied_scope: AttributionScope
  evaluation: EvaluationMetadata
  eligible: boolean
  matches_numerator: boolean
  reasons: ExplanationReason[]
  evidence: AnalysisEvidence[]
  evidence_pagination: EvidencePagination
  discovery_links?: AnalysisEvidence[]
  discovery_links_pagination?: EvidencePagination | null
  caveats: string[]
}
