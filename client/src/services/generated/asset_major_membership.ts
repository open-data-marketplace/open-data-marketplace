import type { ProductMajorSummary } from './product_major_summary'

export interface AssetMajorMembership {
  asset_id: number
  siblings: ProductMajorSummary[]
}
