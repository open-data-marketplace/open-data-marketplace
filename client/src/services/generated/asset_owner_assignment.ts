import type { AssetOwnerUser } from './asset_owner_user'

export interface AssetOwnerAssignment {
  owner: AssetOwnerUser
  owner_since: string
  asset_id: number | null
  asset_name: string | null
}
