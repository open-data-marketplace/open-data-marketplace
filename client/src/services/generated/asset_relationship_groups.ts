import type { AssetRelationshipRead } from './asset_relationship_read'

export interface AssetRelationshipGroups {
  incoming: AssetRelationshipRead[]
  outgoing: AssetRelationshipRead[]
  incoming_total: number
  outgoing_total: number
}
