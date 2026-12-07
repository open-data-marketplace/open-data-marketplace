import type { CheckBusinessRuleItem } from './check_business_rule_item'

export interface CheckBusinessRulePage {
  items: CheckBusinessRuleItem[]
  total: number
  offset: number
  limit: number
  can_link: boolean
}
