export interface KPIDefinition {
  key: "use_cases_without_meaningful_business_value" | "data_products_without_consuming_use_cases" | "data_assets_without_description" | "data_assets_without_effective_data_owner" | "data_products_without_business_terms" | "approved_cdes"
  definition_version: string
  label: string
  description: string
  entity_type: string
  classification: "gap" | "progress"
  desired_direction: "lower_is_better" | "higher_is_better"
  numerator_explanation: string
  denominator_explanation: string
  domain_attribution: string
  caveats: string[]
  drilldown_supported?: boolean
}
