import type { InvestigationScope } from './investigation_scope'
import type { SelectedEntity } from './selected_entity'

export interface InvestigationContext {
  explicit_scope?: InvestigationScope | null
  page_context?: InvestigationScope | null
  page_origin?: "maturity" | "catalogue" | "use_case" | null
  page_metric_id?: "data_product.registered_reuse_pct" | "cde.configured_quality_coverage_pct" | "use_case.missing_recorded_business_value_pct" | null
  selected_metric_id?: "data_product.registered_reuse_pct" | "cde.configured_quality_coverage_pct" | "use_case.missing_recorded_business_value_pct" | null
  definition_version?: string | null
  selected_entity?: SelectedEntity | null
  active_finding_set?: string | null
  evidence_refs?: string[]
  continuation_state?: Record<string, number>
  observed_at?: string | null
  expires_at?: string | null
}
