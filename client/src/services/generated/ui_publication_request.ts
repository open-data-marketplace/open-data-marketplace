export interface UiPublicationRequest {
  version: string
  expected_current_version?: string | null
  expected_revision?: string | null
  confirmed?: true | null
  name?: string | null
  purpose?: string | null
  motivation?: string | null
  new_major?: boolean
  data_product_owner_id?: number | null
  exposed_asset_ids?: number[] | null
}
