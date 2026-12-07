export interface ManualAssetUpdate {
  global_asset_name: string
  version: string
  description?: string | null
  data_type?: string | null
  nullable?: boolean | null
  ordinal_position?: number | null
}
