import type { JsonValue } from './json_value'

export interface AssetAttributeTypeCreate {
  code: string
  name: string
  description?: string | null
  data_type: "string" | "text" | "integer" | "decimal" | "boolean" | "date" | "datetime" | "json"
  is_required?: boolean
  is_multi_value?: boolean
  default_value?: JsonValue
  sort_order?: number
  is_active?: boolean
}
