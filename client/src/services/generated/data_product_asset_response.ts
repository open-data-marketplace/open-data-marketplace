import type { AssetRead } from './asset_read'
import type { ProductMajorSummary } from './product_major_summary'

export interface DataProductAssetResponse {
  id: number
  asset: AssetRead
  asset_type_name: string
  source_system_name: string | null
  sibling_data_products?: ProductMajorSummary[]
}
