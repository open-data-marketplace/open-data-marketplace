import type { AssetTypeSummary } from './asset_type_summary'
import type { AssetAttributes } from './asset_attributes'

export interface AssetSummary {
  id: number
  asset_type_id: number
  name: string
  display_name: string | null
  description?: string | null
  status: "active" | "deprecated" | "archived" | "missing"
  external_qualified_name?: string | null
  asset_type?: AssetTypeSummary | null
  attributes?: AssetAttributes | null
}
