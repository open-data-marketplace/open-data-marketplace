import type { AssetAttributeTypeRead } from './asset_attribute_type_read'
import type { JsonValue } from './json_value'

export interface AssetAttributeRead {
  attribute_type: AssetAttributeTypeRead
  value: JsonValue
}
