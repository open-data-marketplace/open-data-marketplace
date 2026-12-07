import type { SharedMetricResult } from './shared_metric_result'

export interface SharedMetricBlock {
  kind?: "shared_metric"
  data: SharedMetricResult
  evidence_id?: string | null
}
