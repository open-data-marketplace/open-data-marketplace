// OpenAPI schema: RowFilterPolicy-Input
import type { FilterComparison } from './filter_comparison'
import type { FilterGroupInput } from './filter_group_input'

export interface RowFilterPolicyInput {
  filter_id: string
  data_product_id: number
  table_asset_id: number
  predicate: FilterComparison | FilterGroupInput
  referenced_column_asset_ids: number[]
  parameters?: Record<string, string | number | boolean | (string | number | boolean | null)[] | null>
  reason: string
}
