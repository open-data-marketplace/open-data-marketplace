import type { GroupActivityDetail } from './group_activity_detail'

export interface GroupActivity {
  id: number
  actor: string
  timestamp: string
  summary: string
  category?: "filter_policies" | "filter_group" | "authorized_users"
  label?: string | null
  policy_version?: number | null
  details?: GroupActivityDetail[]
}
