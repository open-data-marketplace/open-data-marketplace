export interface Metric {
  kpi_key: "use_cases_without_meaningful_business_value" | "data_products_without_consuming_use_cases" | "data_assets_without_description" | "data_assets_without_effective_data_owner" | "data_products_without_business_terms" | "approved_cdes"
  definition_version: string
  numerator: number
  denominator: number
  percentage: number | null
  percentage_status: "available" | "not_applicable"
}
