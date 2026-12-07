export interface RelationshipResponse {
  id: number
  direction: 'outgoing' | 'incoming'
  subject_term_id: number
  subject_name: string
  subject_kind?: 'business_term' | 'business_object' | 'business_attribute'
  subject_glossary_id: number
  relationship_type_id: number
  type_key: string
  type_label: string
  type_inverse_label: string | null
  object_term_id: number
  object_name: string
  object_kind?: 'business_term' | 'business_object' | 'business_attribute'
  object_glossary_id: number
  owning_glossary_id: number
  is_critical: boolean
  replaces_relationship_id?: number | null
  state: 'draft' | 'published' | 'retired'
  pending_retirement: boolean
  introduced_revision_id: number | null
  retired_revision_id: number | null
  created_by_id: number | null
  updated_by_id: number | null
  creator_application_id?: number | null
  updater_application_id?: number | null
  row_version: number
  created_at: string
  updated_at: string
}
