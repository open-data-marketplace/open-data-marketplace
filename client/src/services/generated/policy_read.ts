import type { ScopeRuleRead } from './scope_rule_read'
import type { DomainRuleRead } from './domain_rule_read'

export interface PolicyRead {
  id: number
  source_system_id: number
  version: number
  revision: number
  status: "draft" | "published"
  default_scan_action: "include" | "exclude"
  unmatched_domain_action: "source_default" | "unassigned"
  catalog_review_enabled?: boolean
  scope_rules: ScopeRuleRead[]
  domain_rules: DomainRuleRead[]
  author_id: number | null
  created_at: string
  updated_at: string
  published_at: string | null
}
