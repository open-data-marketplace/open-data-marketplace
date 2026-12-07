import type { AssetEditOwner } from './asset_edit_owner'

export interface AssetBusinessMetadataRead {
  id: number
  description: string | null
  owner: AssetEditOwner | null
  updated_at: string
}
