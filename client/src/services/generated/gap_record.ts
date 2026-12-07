import type { EntitySummary } from './entity_summary'
import type { Attribution } from './attribution'

export interface GapRecord {
  entity: EntitySummary
  attribution: Attribution
  matched_kpi_keys: ("use_cases_without_meaningful_business_value" | "data_products_without_consuming_use_cases" | "data_assets_without_description" | "data_assets_without_effective_data_owner" | "data_products_without_business_terms" | "approved_cdes")[]
  reason_codes: string[]
}
