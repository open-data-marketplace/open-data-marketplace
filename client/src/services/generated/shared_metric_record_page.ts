import type { SharedMetricRecord } from './shared_metric_record'

export interface SharedMetricRecordPage {
  metric_id: "data_product.registered_reuse_pct" | "cde.configured_quality_coverage_pct" | "use_case.missing_recorded_business_value_pct"
  definition_version?: string
  requested_domain_ids: number[]
  resolved_domain_ids: number[]
  include_enterprise_shared: boolean
  include_unassigned: boolean
  total: number
  offset: number
  limit: number
  records: SharedMetricRecord[]
  has_more: boolean
  evaluated_at: string
}
