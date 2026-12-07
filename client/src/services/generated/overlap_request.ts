export interface OverlapRequest {
  domain_ids?: number[] | null
  domain_scope?: "direct" | "descendants"
  include_enterprise_shared?: boolean | null
  include_unassigned?: boolean | null
  page?: number
  page_size?: number
  sort_order?: "asc" | "desc"
  entity_type: "data_product" | "data_asset"
  kpi_keys: ("use_cases_without_meaningful_business_value" | "data_products_without_consuming_use_cases" | "data_assets_without_description" | "data_assets_without_effective_data_owner" | "data_products_without_business_terms" | "approved_cdes")[]
  match_mode?: "all_of" | "any_of"
  sort_by?: "display_name" | "id"
}
