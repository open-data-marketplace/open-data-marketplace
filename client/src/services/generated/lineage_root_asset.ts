import type { AssetTypeSummary } from './asset_type_summary'

export interface LineageRootAsset {
  id: number
  name: string
  display_name: string | null
  asset_type: AssetTypeSummary
  external_qualified_name: string | null
}
