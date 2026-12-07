import type { CatalogRuleInput } from './catalog_rule_input'
import type { PolicyInput } from './policy_input'

export interface CatalogOperation {
  revision: number
  operation: "upsert" | "delete" | "convert" | "restore"
  key?: string | null
  rule?: CatalogRuleInput | null
  restore?: PolicyInput | null
  request_id?: string | null
  editor_revision?: number | null
}
