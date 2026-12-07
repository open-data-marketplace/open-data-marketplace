import type { FilterGroupPolicyInput } from './filter_group_policy_input'

export interface GroupSaveInput {
  settings: FilterGroupPolicyInput
  group_revision: number
  active_policy_id: number | null
}
