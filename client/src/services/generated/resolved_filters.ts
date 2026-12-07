export interface ResolvedFilters {
  requested_domain_ids: number[]
  domain_scope: "direct" | "descendants"
  resolved_domain_ids: number[]
  include_enterprise_shared: boolean
  include_unassigned: boolean
  kpi_keys: ("use_cases_without_meaningful_business_value" | "data_products_without_consuming_use_cases" | "data_assets_without_description" | "data_assets_without_effective_data_owner" | "data_products_without_business_terms" | "approved_cdes")[]
}
