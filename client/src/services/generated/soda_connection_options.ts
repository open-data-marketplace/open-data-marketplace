import type { SodaBusinessRuleMapping } from './soda_business_rule_mapping'
import type { SodaTargetConnection } from './soda_target_connection'

export interface SodaConnectionOptions {
  datasource_ids?: string[]
  catalog_asset_ids?: Record<string, number> | null
  datasource_names?: Record<string, string>
  business_rule_mapping?: SodaBusinessRuleMapping | null
  target_connections?: SodaTargetConnection[] | null
  selected_catalog_locators?: Record<string, string> | null
  catalog_mapping_issues?: Record<string, "ambiguous" | "excluded" | "not_mapped"> | null
}
