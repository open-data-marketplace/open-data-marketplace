import type { FilterGroupPolicyRead } from './filter_group_policy_read'

export interface GroupPreview {
  policy?: FilterGroupPolicyRead | null
  token: string
  included: number
  excluded: number
  pending: number
  conflicts: number
  domain_changes: number
  ownership_exceptions?: number
  leaving_scope: number
  new_assets?: number | null
  new_eligible_containers?: number
}
