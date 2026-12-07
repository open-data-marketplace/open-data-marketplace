export interface AssetMoveRequest {
  asset_ids: number[]
  destination_source_system_id: number
  token: string
  validation_token: string
}
