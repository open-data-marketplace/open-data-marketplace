export interface SourceRelationshipRead {
  id: number
  source_asset_id: number
  source_name: string
  relationship_type_code: string
  relationship_type_name: string
  target_asset_id: number
  target_name: string
}
