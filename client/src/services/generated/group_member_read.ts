import type { GroupMemberDomain } from './group_member_domain'

export interface GroupMemberRead {
  user_id: number
  name: string
  is_disabled: boolean
  domains?: GroupMemberDomain[]
}
