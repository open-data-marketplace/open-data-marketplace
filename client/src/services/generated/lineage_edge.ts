import type { JsonValue } from './json_value'

export interface LineageEdge {
  id: number
  source_asset_id: number
  target_asset_id: number
  relationship_type?: "data_flow"
  metadata: Record<string, JsonValue> | null
}
