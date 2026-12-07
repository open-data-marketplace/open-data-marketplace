import type { CoverageDefinition } from './coverage_definition'
import type { CoverageMetric } from './coverage_metric'
import type { CoverageRow } from './coverage_row'
import type { CoverageFilters } from './coverage_filters'
import type { EvaluationMetadata } from './evaluation_metadata'

export interface CoverageOverview {
  definitions: CoverageDefinition[]
  summary: CoverageMetric[]
  rows: CoverageRow[]
  filters: CoverageFilters
  evaluation: EvaluationMetadata
  coverage_policy?: string
}
