import type { KPIDefinition } from './kpidefinition'
import type { AttributionScope } from './attribution_scope'
import type { Metric } from './metric'
import type { EntityRecord } from './entity_record'
import type { EvaluationMetadata } from './evaluation_metadata'

export interface DrilldownPage {
  definition: KPIDefinition
  population: "numerator" | "denominator"
  applied_scope: AttributionScope
  metric: Metric
  total: number
  page: number
  page_size: number
  records: EntityRecord[]
  evaluation: EvaluationMetadata
  source_system_ids?: number[] | null
  source_unassigned?: boolean
}
