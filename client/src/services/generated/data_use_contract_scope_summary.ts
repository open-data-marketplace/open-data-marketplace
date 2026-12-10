export interface DataUseContractScopeSummary {
  revision_number: number
  validation_status?: "valid" | "invalid" | "unknown"
  table_count?: number | null
  projected_column_count?: number | null
  bundle_count?: number | null
  included_bundle_count?: number | null
}
