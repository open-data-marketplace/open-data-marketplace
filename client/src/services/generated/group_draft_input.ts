import type { FilterGroupPolicyInput } from './filter_group_policy_input'
import type { PolicyInput } from './policy_input'

export interface GroupDraftInput {
  settings: FilterGroupPolicyInput | PolicyInput
  revision?: number | null
}
