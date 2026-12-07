import type { GroupSourceRule } from './group_source_rule'
import type { GroupMemberRead } from './group_member_read'
import type { Capabilities } from './capabilities'

export interface GroupRead {
  name: string
  description?: string
  source_rule_key?: string | null
  domain_id?: number | null
  active?: boolean
  id: number
  source_system_id: number
  revision: number
  active_policy_id: number | null
  author_id: number
  created_at: string
  updated_at: string
  source_rule: GroupSourceRule | null
  members: GroupMemberRead[]
  scope_count?: number
  published_version?: number | null
  capabilities: Capabilities
}
