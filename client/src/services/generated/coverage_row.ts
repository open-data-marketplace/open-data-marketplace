import type { Attribution } from './attribution'
import type { CoverageMetric } from './coverage_metric'

export interface CoverageRow {
  attribution: Attribution
  metrics: CoverageMetric[]
}
