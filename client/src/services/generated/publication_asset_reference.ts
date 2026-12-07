export interface PublicationAssetReference {
  asset_id: number
  qualified_name: string | null
  kind: string | null
  catalog_name: string | null
  logical_names?: string[]
  details_authorized?: boolean
}
