import type { ScanScopeCounts } from './scan_scope_counts'
import type { ScanScopeMilestone } from './scan_scope_milestone'

export interface ScanScopeReportItem {
  scope_id: string
  parent_scope_id: string | null
  kind: string
  name: string
  status: "processing" | "completed" | "warning" | "failed" | "cancelled" | "skipped" | "unknown"
  started_at: string | null
  completed_at: string | null
  duration_seconds: number | null
  children_count: number
  counts: ScanScopeCounts
  direct_counts: ScanScopeCounts
  partial: boolean
  missing_partial: boolean
  missing_detection: string
  information: string
  explanation: string | null
  milestones: ScanScopeMilestone[]
  received_by_type: Record<string, number>
  origin: "retained" | "legacy" | "context"
}
