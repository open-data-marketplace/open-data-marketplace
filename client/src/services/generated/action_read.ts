export interface ActionRead {
  id: number
  issue_id: number
  title: string
  description: string | null
  assigned_to_id: number | null
  assigned_team_name?: string | null
  application_domain_id: number | null
  status: string
  target_at: string | null
  completed_at: string | null
  completion_summary: string | null
  cancellation_reason: string | null
  version: number
}
