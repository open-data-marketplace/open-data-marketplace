import type { DataProductAssetResponse } from './data_product_asset_response'

export interface DataProductAssetPage {
  items: DataProductAssetResponse[]
  total: number
  removal_allowed: boolean
  removal_blocked_reason: string | null
  publication_required: boolean
}
