import type { PolicyRead } from './policy_read'
import type { CatalogItem } from './catalog_item'
import type { CatalogCounts } from './catalog_counts'
import type { CatalogRuleRead } from './catalog_rule_read'
import type { SourceSystemDataDomain } from './source_system_data_domain'
import type { CatalogConflict } from './catalog_conflict'

export interface CatalogWorklist {
  policy: PolicyRead
  items: CatalogItem[]
  total: number
  counts: CatalogCounts
  rules: CatalogRuleRead[]
  domains: SourceSystemDataDomain[]
  allow_shared?: boolean
  allow_unassigned?: boolean
  enabled: boolean
  validation?: CatalogConflict[]
  delegated_rule_keys?: string[]
  delegated_domain_ids?: number[]
}
