// OpenAPI query: /source-systems/{system_id}/scan-history/{operation_id}/scopes
export interface ScopeReportFilters {
  search?: string
  status?: "processing" | "completed" | "warning" | "failed" | "cancelled" | "skipped" | "unknown" | null
  changes_only?: boolean
  sort?: "started" | "name" | "status"
  parent_scope_id?: string | null
  offset?: number
  limit?: number
}
