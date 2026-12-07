export interface SourcesRequest {
  domain_ids?: number[] | null
  domain_scope?: "direct" | "descendants"
  include_enterprise_shared?: boolean | null
  include_unassigned?: boolean | null
  page?: number
  page_size?: number
  sort_order?: "asc" | "desc"
  source_system_ids?: number[] | null
  source_unassigned?: boolean
  kpi_keys?: ("data_assets_without_description" | "data_assets_without_effective_data_owner")[]
  sort_by?: "missing_description" | "missing_owner" | "both"
  sort_metric?: "count" | "percentage"
}
