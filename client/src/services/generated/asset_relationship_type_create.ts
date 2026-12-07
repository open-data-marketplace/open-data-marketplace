import type { AssetRelationshipTypeConstraintInput } from './asset_relationship_type_constraint_input'

export interface AssetRelationshipTypeCreate {
  code: string
  name: string
  description?: string | null
  allow_self?: boolean
  is_active?: boolean
  constraints?: AssetRelationshipTypeConstraintInput[]
}
