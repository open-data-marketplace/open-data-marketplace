export interface RelationshipTypeUpdate {
  label: string
  description: string
  inverse_label?: string | null
  hierarchical?: boolean
  acyclic?: boolean
  allow_self?: boolean
}
