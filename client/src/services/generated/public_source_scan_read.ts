export interface PublicSourceScanRead {
  id: number
  status: "succeeded" | "partially_succeeded" | "failed" | "cancelled"
  created_at: string
  started_at: string | null
  completed_at: string | null
  schemas_discovered: number
  tables_discovered: number
  columns_discovered: number
  collections_discovered: number
  fields_discovered: number
  assets_created: number
  assets_updated: number
  assets_marked_missing: number
  quality_metrics_json?: Record<string, number> | null
}
