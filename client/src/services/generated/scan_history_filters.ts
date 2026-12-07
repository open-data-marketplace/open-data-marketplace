// OpenAPI query: /source-systems/{system_id}/scan-history
export interface ScanHistoryFilters {
  operation?: "metadata_scan" | "catalog_listing" | "quality_scan" | "lineage_extraction" | null
  search?: string
  status?: "queued" | "running" | "succeeded" | "partially_succeeded" | "failed" | "cancelled" | null
  origin?: string | null
  requested_by_id?: number | null
  since?: string | null
  until?: string | null
  diagnostic_code?: string | null
  offset?: number
  limit?: number
}
