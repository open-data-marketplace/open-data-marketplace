import type { AssetAttributeRead } from './asset_attribute_read'

export interface AssetAttributes {
  items: AssetAttributeRead[]
  missing_required_codes: string[]
}
