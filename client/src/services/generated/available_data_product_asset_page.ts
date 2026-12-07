import type { AvailableDataProductAssetResponse } from './available_data_product_asset_response'
import type { ProductAssetSource } from './product_asset_source'

export interface AvailableDataProductAssetPage {
  items: AvailableDataProductAssetResponse[]
  total: number
  sources?: ProductAssetSource[] | null
}
