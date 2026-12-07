export interface ScanScopeProgress {
  scope_id: string
  catalog_name: string
  schema_name?: string | null
  status?: "processing" | "completed" | "warning" | "failed" | "cancelled"
  discovered?: number
  created?: number
  updated?: number
  unchanged?: number
  started_at: string
  completed_at?: string | null
  duration_ms?: number | null
}
