import type { AssetTypeSummary } from './asset_type_summary'
import type { SourceSystemSummary } from './source_system_summary'
import type { LineageAssetContext } from './lineage_asset_context'

export interface LineageNode {
  id: number
  name: string
  display_name: string | null
  asset_type: AssetTypeSummary
  status: "active" | "deprecated" | "archived" | "missing"
  source_system: SourceSystemSummary | null
  external_qualified_name: string | null
  catalog: LineageAssetContext | null
  schema: LineageAssetContext | null
  table: LineageAssetContext | null
  distance: number
  direction: "root" | "upstream" | "downstream" | "both"
}
