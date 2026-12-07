import type { SourceOverviewScan } from './source_overview_scan'

export interface SourceSystemOverviewRead {
  days: number
  period_started_at: string
  as_of: string
  scans_total: number
  scans_succeeded: number
  scans_partial: number
  assets_created: number
  quality_check_count?: number | null
  quality_metrics_json?: Record<string, number> | null
  chart_scans: SourceOverviewScan[]
  recent_scans: SourceOverviewScan[]
  latest_completed_scan: SourceOverviewScan | null
  last_successful_scan: SourceOverviewScan | null
}
