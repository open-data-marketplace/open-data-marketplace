import type { GroupRunResults } from './group_run_results'

export interface GroupRunRead {
  results: GroupRunResults
  id: number
  source_policy_id: number | null
  group_policy_id: number | null
  status: string
  job_kind: string
}
