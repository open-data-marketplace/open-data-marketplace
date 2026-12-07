import type { DrilldownPage } from './drilldown_page'

export interface RecordsBlock {
  kind?: "records"
  data: DrilldownPage
  evidence_id?: string | null
  continuation_ref?: string | null
}
