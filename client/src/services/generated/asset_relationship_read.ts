import type { AssetRelationshipTypeRead } from './asset_relationship_type_read'
import type { AssetSummary } from './asset_summary'

export interface AssetRelationshipRead {
  id: number
  relationship_type_id: number
  source_asset_id: number
  target_asset_id: number
  metadata_json: Record<string, unknown> | null
  relationship_type: AssetRelationshipTypeRead
  source_asset: AssetSummary
  target_asset: AssetSummary
  created_at: string
  updated_at: string
}
