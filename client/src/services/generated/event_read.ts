export interface EventRead {
  id: number
  event_type: string
  previous_value: unknown | null
  new_value: unknown | null
  actor_kind: string
  actor_id: number | null
  actor_name: string | null
  occurred_at: string
  reason: string | null
}
