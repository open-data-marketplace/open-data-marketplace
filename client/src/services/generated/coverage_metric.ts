export interface CoverageMetric {
  key: "approved_cdes_with_data_quality_coverage_gaps" | "data_products_with_data_quality_coverage_gaps" | "source_systems_with_data_quality_coverage_gaps" | "data_assets_without_active_checks"
  numerator: number
  denominator: number
  percentage: number | null
  percentage_status: "available" | "not_applicable"
  fully_covered: number
  partially_covered: number
  uncovered: number
  unmapped: number
}
