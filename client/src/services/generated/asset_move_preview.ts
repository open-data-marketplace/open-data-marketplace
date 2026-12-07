import type { AssetMoveItem } from './asset_move_item'

export interface AssetMovePreview {
  items: AssetMoveItem[]
  asset_count: number
  child_count: number
  token: string
}
