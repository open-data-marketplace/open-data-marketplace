export interface ActionPatch {
  expected_version: number
  action_expected_version: number
  title?: string | null
  description?: string | null
  assigned_to_id?: number | null
  assigned_team_name?: string | null
  application_domain_id?: number | null
  target_at?: string | null
  status?: "TODO" | "IN_PROGRESS" | "BLOCKED" | "DONE" | "CANCELLED" | null
  completion_summary?: string | null
  cancellation_reason?: string | null
}
