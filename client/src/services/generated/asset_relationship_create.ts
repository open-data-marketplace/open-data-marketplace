export interface AssetRelationshipCreate {
  relationship_type_id: number
  source_asset_id: number
  target_asset_id: number
  metadata_json?: Record<string, unknown> | null
}
