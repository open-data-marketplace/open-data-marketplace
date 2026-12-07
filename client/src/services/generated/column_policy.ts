import type { JsonValue } from './json_value'

export interface ColumnPolicy {
  data_product_id: number
  table_asset_id: number
  column_asset_id: number
  action: "include" | "exclude" | "mask"
  masking_policy_id?: string | null
  masking_policy_version?: string | null
  parameters?: Record<string, JsonValue>
  expected_output_type?: string | null
  reason: string
}
