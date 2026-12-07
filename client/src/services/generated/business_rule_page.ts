import type { BusinessRuleListItem } from './business_rule_list_item'
import type { BusinessRuleSummary } from './business_rule_summary'

export interface BusinessRulePage {
  items: BusinessRuleListItem[]
  total: number
  offset: number
  limit: number
  summary: BusinessRuleSummary
}
