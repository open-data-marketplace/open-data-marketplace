export interface RemediationActionDraft {
  title: string
  assigned_to_id: number | null
  estimated_working_days: number
  assigned_to_name: string | null
  target_date: string
}
