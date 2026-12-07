import type { JsonValue } from './json_value'
import type { AssetTypeSummary } from './asset_type_summary'

export interface AssetAttributeTypeListItem {
  id: number
  asset_type_id: number
  code: string
  name: string
  description: string | null
  data_type: "string" | "text" | "integer" | "decimal" | "boolean" | "date" | "datetime" | "json"
  is_required: boolean
  is_multi_value: boolean
  default_value: JsonValue
  sort_order: number
  is_active: boolean
  created_at: string
  updated_at: string
  asset_type: AssetTypeSummary
  has_values: boolean
}
