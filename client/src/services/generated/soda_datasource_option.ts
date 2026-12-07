export interface SodaDatasourceOption {
  id: string
  name: string
  label: string
  catalog_asset_id?: number | null
  saved_catalog_asset_id?: number | null
  catalog_name?: string | null
  target_source_system_id?: number | null
  target_connection_name?: string | null
  mapping_status?: "mapped" | "not_mapped" | "not_validated" | "ambiguous" | "excluded"
  mapping_reason?: string | null
}
