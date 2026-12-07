import type { AssetOwnerAssignment } from './asset_owner_assignment'

export interface AssetOwnership {
  effective?: AssetOwnerAssignment | null
  conflicts?: AssetOwnerAssignment[]
}
