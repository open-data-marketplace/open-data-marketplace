export interface TaxonomyRelationshipPreview {
  subject: string
  relationship_type: string
  object: string
  subject_source_uri: string
  predicate_uri: string
  object_source_uri: string
  subject_term_id?: number | null
  object_term_id?: number | null
}
