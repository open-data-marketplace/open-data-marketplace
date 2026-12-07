export interface IssuePatch {
  expected_version: number
  title?: string | null
  description?: string | null
  expected_state?: string | null
  business_impact?: string | null
  root_cause?: string | null
  acceptance_criteria?: string | null
  resolution_summary?: string | null
  target_at?: string | null
  suggested_assignee_id?: number | null
}
