export interface AssetReference {
  id: number
  name: string
  asset_type_id: number
  asset_type_name: string
  asset_type_code?: string | null
  source_system_id: number | null
  source_system_name?: string | null
  data_domain_id?: number | null
  data_domain_name?: string | null
}
