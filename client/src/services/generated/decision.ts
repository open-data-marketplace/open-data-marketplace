export interface Decision {
  filter_group_id?: number | null
  group_policy_id?: number | null
  group_rule_index?: number | null
  inherited_domain_suspended?: boolean
  pending?: boolean
  platform_locked?: boolean
  eligible: boolean
  domain_kind: "domain" | "enterprise_shared" | "unassigned"
  domain_id?: number | null
  domain_rule_id?: number | null
  conflict?: boolean
  explanation?: string[]
}
