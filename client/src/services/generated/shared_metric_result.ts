export interface SharedMetricResult {
  metric_id: "data_product.registered_reuse_pct" | "cde.configured_quality_coverage_pct" | "use_case.missing_recorded_business_value_pct"
  definition_version?: string
  evaluated_at: string
  requested_domain_ids: number[]
  resolved_domain_ids: number[]
  include_enterprise_shared: boolean
  include_unassigned: boolean
  lifecycle_filters: string[]
  numerator: number
  denominator: number
  percentage: string | null
  unit?: "percent"
  rounding_policy?: "one_decimal_half_up"
  measurement_status: "measured" | "not_applicable" | "unavailable"
  completeness: "complete" | "partial" | "unknown"
  limitations?: string[]
  breakdowns: Record<string, number>
  evidence_refs?: string[]
}
