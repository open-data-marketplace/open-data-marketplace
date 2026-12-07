export interface ScanQueueItem {
  id: number
  source_system_id: number
  source_name: string
  source_type: string
  scope_label: string
  trigger_type: "manual" | "scheduled" | "api"
  requested_by: string
  status: "queued" | "running" | "succeeded" | "partially_succeeded" | "failed" | "cancelled"
  phase: string | null
  waiting_for_id: number | null
  created_at: string
  started_at: string | null
  completed_at: string | null
  can_cancel: boolean
}
