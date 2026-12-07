export interface LineageScheduleRead {
  is_enabled: boolean
  interval_minutes?: number
  source_system_id: number
  next_run_at?: string | null
  last_enqueued_at?: string | null
  created_at?: string | null
  updated_at?: string | null
}
