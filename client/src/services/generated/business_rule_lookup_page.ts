import type { BusinessRuleLookupItem } from './business_rule_lookup_item'

export interface BusinessRuleLookupPage {
  items: BusinessRuleLookupItem[]
  total: number
  offset: number
  limit: number
}
