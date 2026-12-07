import type { DrilldownPage } from './drilldown_page'
import type { SharedMetricRecordPage } from './shared_metric_record_page'

export interface ContinuationPage {
  page: DrilldownPage | SharedMetricRecordPage
  continuation_ref: string | null
  evidence_id?: string | null
  notice?: string
}
