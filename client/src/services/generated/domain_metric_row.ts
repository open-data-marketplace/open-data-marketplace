import type { Attribution } from './attribution'
import type { Metric } from './metric'

export interface DomainMetricRow {
  attribution: Attribution
  metrics: Metric[]
}
