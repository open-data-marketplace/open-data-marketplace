export interface AuditStatistics {
  event_count: number
  subjects_changed: number
  unique_actors: number
  latest_event_at: string | null
}
