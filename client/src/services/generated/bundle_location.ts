export interface BundleLocation {
  source_system_id: number
  source_system_code: string
  source_type: string
  environment?: string | null
  catalog: string
  schema_name: string
  volume: string
  volume_asset_id: number
  directory_parts?: string[]
  server_reference: string
  canonical_uri: string
}
