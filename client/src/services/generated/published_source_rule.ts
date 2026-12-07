import type { RuleFilterGroup } from './rule_filter_group'

export interface PublishedSourceRule {
  name: string
  match?: "exact" | "glob" | "regex"
  pattern: string
  parent_identity?: string | null
  enabled?: boolean
  logical_key?: string | null
  kind: "catalog" | "database" | "schema"
  id: number
  category: "scope" | "domain"
  action: "include" | "exclude" | "domain" | "enterprise_shared" | "unassigned"
  domain_name?: string | null
  filter_groups: RuleFilterGroup[]
}
