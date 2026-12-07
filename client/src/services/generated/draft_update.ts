import type { ScopeRuleInput } from './scope_rule_input'
import type { DomainRuleInput } from './domain_rule_input'

export interface DraftUpdate {
  catalog_review_enabled?: boolean
  default_scan_action?: "include" | "exclude"
  unmatched_domain_action?: "source_default" | "unassigned"
  scope_rules?: ScopeRuleInput[]
  domain_rules?: DomainRuleInput[]
  revision: number
}
