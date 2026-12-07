export interface SourceSystemSyncScheduleRead {
  is_enabled?: boolean
  interval_minutes?: number | null
  cron_expression?: string | null
  timezone?: string
  id: number
  source_system_id: number
  next_run_at: string | null
  last_enqueued_at: string | null
  created_at: string
  updated_at: string
}
