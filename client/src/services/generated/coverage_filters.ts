export interface CoverageFilters {
  requested_domain_ids: number[]
  domain_scope: "direct" | "descendants"
  resolved_domain_ids: number[]
  include_enterprise_shared: boolean
  include_unassigned: boolean
  kpi_keys: ("approved_cdes_with_data_quality_coverage_gaps" | "data_products_with_data_quality_coverage_gaps" | "source_systems_with_data_quality_coverage_gaps" | "data_assets_without_active_checks")[]
}
