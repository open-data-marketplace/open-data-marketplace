import type { GroupFilterInput } from './group_filter_input'

export interface FilterPreviewInput {
  candidate: GroupFilterInput
  existing_filter_id?: string | null
  policy_id?: number | null
}
