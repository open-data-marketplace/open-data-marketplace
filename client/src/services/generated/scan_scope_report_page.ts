import type { ScanScopeReportItem } from './scan_scope_report_item'

export interface ScanScopeReportPage {
  items: ScanScopeReportItem[]
  total: number
  available: boolean
  status_options: ("processing" | "completed" | "warning" | "failed" | "cancelled" | "skipped" | "unknown")[]
  missing_assessed?: boolean
}
