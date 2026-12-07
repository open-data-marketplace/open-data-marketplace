export interface AssetCreate {
  asset_type_id: number
  name: string
  display_name?: string | null
  description?: string | null
  status?: "active" | "deprecated" | "archived"
  source_system_id?: number | null
  data_owner_id?: number | null
  external_id?: string | null
  external_qualified_name?: string | null
  external_url?: string | null
  metadata_json?: Record<string, unknown> | null
}
