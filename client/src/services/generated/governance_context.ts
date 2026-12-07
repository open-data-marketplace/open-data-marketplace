import type { EntitySummary } from './entity_summary'
import type { AttributionScope } from './attribution_scope'
import type { EvaluationMetadata } from './evaluation_metadata'
import type { ContextSection } from './context_section'

export interface GovernanceContext {
  entity: EntitySummary
  authorization_scope: "enterprise"
  applied_scope: AttributionScope
  evaluation: EvaluationMetadata
  sections: ContextSection[]
}
