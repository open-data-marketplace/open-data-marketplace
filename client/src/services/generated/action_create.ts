export interface ActionCreate {
  expected_version: number
  title: string
  description?: string | null
  assigned_to_id?: number | null
  assigned_team_name?: string | null
  application_domain_id?: number | null
  target_at?: string | null
}
