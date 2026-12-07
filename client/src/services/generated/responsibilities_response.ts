import type { ResolvedFilters } from './resolved_filters'
import type { EvaluationMetadata } from './evaluation_metadata'
import type { KPIDefinition } from './kpidefinition'
import type { ResponsibilitiesRequest } from './responsibilities_request'
import type { ResponsibilityContext } from './responsibility_context'

export interface ResponsibilitiesResponse {
  applied_scope: ResolvedFilters
  evaluation: EvaluationMetadata
  definitions: KPIDefinition[]
  limitations: string[]
  request: ResponsibilitiesRequest
  entity_total: number
  assignment_total: number
  records: ResponsibilityContext[]
}
