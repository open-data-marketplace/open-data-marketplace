export interface IssueRevisionRead {
  id: number
  revision_number: number
  parent_revision_id: number | null
  status: string
  change_type: string
  actor_name: string | null
  reason: string | null
  created_at: string
}
