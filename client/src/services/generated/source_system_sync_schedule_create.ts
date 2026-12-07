export interface SourceSystemSyncScheduleCreate {
  is_enabled?: boolean
  interval_minutes?: number | null
  cron_expression?: string | null
  timezone?: string
}
