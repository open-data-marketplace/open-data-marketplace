import type { FilterGroupPolicyInput } from './filter_group_policy_input'

export interface FilterGroupPolicyRead {
  id: number
  source_system_id: number
  group_id: number
  version: number
  revision: number
  group_revision: number
  status: string
  settings: FilterGroupPolicyInput
  author_id: number
  published_at: string | null
  created_at: string
  updated_at: string
}
