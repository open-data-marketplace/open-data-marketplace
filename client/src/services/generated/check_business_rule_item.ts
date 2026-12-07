import type { UserDomainReference } from './user_domain_reference'

export interface CheckBusinessRuleItem {
  id: number
  rule_key: string
  name: string
  code: string
  description: string | null
  version: number
  status: "draft" | "published" | "retired"
  data_domain: UserDomainReference
  can_manage: boolean
}
