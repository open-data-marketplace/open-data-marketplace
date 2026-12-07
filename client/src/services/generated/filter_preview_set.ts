import type { FilterPreviewAsset } from './filter_preview_asset'

export interface FilterPreviewSet {
  count: number | null
  known_count: number
  items: FilterPreviewAsset[]
}
