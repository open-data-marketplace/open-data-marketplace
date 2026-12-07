import type { AssetRelationshipTypeConstraintInput } from './asset_relationship_type_constraint_input'

export interface AssetRelationshipTypeRead {
  id: number
  code: string
  name: string
  description: string | null
  allow_self: boolean
  is_active: boolean
  is_system_default: boolean
  constraints: AssetRelationshipTypeConstraintInput[]
  created_at: string
  updated_at: string
}
