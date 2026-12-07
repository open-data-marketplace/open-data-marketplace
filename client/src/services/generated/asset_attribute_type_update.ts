import type { JsonValue } from './json_value'

export interface AssetAttributeTypeUpdate {
  name?: string | null
  description?: string | null
  data_type?: "string" | "text" | "integer" | "decimal" | "boolean" | "date" | "datetime" | "json" | null
  is_required?: boolean | null
  is_multi_value?: boolean | null
  default_value?: JsonValue
  sort_order?: number | null
  is_active?: boolean | null
}
