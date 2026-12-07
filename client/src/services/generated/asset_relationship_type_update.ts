import type { AssetRelationshipTypeConstraintInput } from './asset_relationship_type_constraint_input'

export interface AssetRelationshipTypeUpdate {
  name?: string | null
  description?: string | null
  allow_self?: boolean | null
  is_active?: boolean | null
  constraints?: AssetRelationshipTypeConstraintInput[] | null
}
