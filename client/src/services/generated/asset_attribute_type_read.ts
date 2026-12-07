import type { JsonValue } from './json_value'

export interface AssetAttributeTypeRead {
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
}
