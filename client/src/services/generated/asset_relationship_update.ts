export interface AssetRelationshipUpdate {
  relationship_type_id?: number | null
  source_asset_id?: number | null
  target_asset_id?: number | null
  metadata_json?: Record<string, unknown> | null
}
