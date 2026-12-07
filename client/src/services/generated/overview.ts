import type { KPIDefinition } from './kpidefinition'
import type { Metric } from './metric'
import type { DomainMetricRow } from './domain_metric_row'
import type { ResolvedFilters } from './resolved_filters'
import type { EvaluationMetadata } from './evaluation_metadata'

export interface Overview {
  definitions: KPIDefinition[]
  summary: Metric[]
  rows: DomainMetricRow[]
  filters: ResolvedFilters
  evaluation: EvaluationMetadata
}
