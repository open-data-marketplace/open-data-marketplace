export interface SourceOverviewScan {
  id: number
  status: "queued" | "running" | "succeeded" | "partially_succeeded" | "failed" | "cancelled"
  created_at: string
  started_at: string | null
  completed_at: string | null
  assets_created: number
  assets_updated: number
  assets_marked_missing: number
  quality_metrics_json?: Record<string, number> | null
}
