import type { InvestigationScope } from './investigation_scope'

export interface AssistantPageContext {
  origin: "maturity" | "catalogue" | "use_case"
  scope?: InvestigationScope | null
  metric_id?: "data_product.registered_reuse_pct" | "cde.configured_quality_coverage_pct" | "use_case.missing_recorded_business_value_pct" | null
}
