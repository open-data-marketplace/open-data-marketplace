import type { BusinessRuleVersionListItem } from './business_rule_version_list_item'

export interface BusinessRuleVersionPage {
  items: BusinessRuleVersionListItem[]
  total: number
  offset: number
  limit: number
}
