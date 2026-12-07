export interface CoverageDefinition {
  key: "approved_cdes_with_data_quality_coverage_gaps" | "data_products_with_data_quality_coverage_gaps" | "source_systems_with_data_quality_coverage_gaps" | "data_assets_without_active_checks"
  version?: string
  label: string
  entity_type: string
  association_basis: string
  denominator_explanation: string
  caveat?: string
}
