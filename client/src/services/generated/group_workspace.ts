import type { GroupRead } from './group_read'
import type { GroupSourceRule } from './group_source_rule'

export interface GroupWorkspace {
  groups: GroupRead[]
  can_create: boolean
  can_view_platform_policy: boolean
  delegated_catalogs: number
  boundary_conflicts: number
  inclusion_rules: GroupSourceRule[]
}
