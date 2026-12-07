import type { ScopeRuleInput } from './scope_rule_input'

export interface GroupSourceRule {
  key: string
  name: string
  rules: ScopeRuleInput[]
  domain_kind: "domain" | "enterprise_shared" | "unassigned"
  domain_id: number | null
  domain_name: string
  connected_group_id?: number | null
}
