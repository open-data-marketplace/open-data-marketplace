export interface RelationshipCreate {
  relationship_type_id: number
  object_term_id: number
  is_critical?: boolean
}
