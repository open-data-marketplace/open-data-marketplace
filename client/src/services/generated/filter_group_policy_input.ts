import type { GroupFilterInput } from './group_filter_input'
import type { DomainRuleInput } from './domain_rule_input'

export interface FilterGroupPolicyInput {
  catalog_review_enabled?: false
  default_scan_action?: "include"
  unmatched_domain_action?: "source_default"
  scope_rules?: GroupFilterInput[]
  domain_rules?: DomainRuleInput[]
}
