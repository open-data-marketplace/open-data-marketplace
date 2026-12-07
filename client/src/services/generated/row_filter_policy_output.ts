// OpenAPI schema: RowFilterPolicy-Output
import type { FilterComparison } from './filter_comparison'
import type { FilterGroupOutput } from './filter_group_output'

export interface RowFilterPolicyOutput {
  filter_id: string
  data_product_id: number
  table_asset_id: number
  predicate: FilterComparison | FilterGroupOutput
  referenced_column_asset_ids: number[]
  parameters?: Record<string, string | number | boolean | (string | number | boolean | null)[] | null>
  reason: string
}
