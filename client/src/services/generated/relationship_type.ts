export interface RelationshipType {
  id: number
  glossary_id: number
  key: string
  label: string
  description: string
  inverse_label: string | null
  hierarchical: boolean
  acyclic: boolean
  allow_self: boolean
  state: 'active' | 'retired'
  retired_at: string | null
  retired_by_id: number | null
  created_by_id: number | null
  updated_by_id: number | null
  creator_application_id?: number | null
  updater_application_id?: number | null
  row_version: number
  created_at: string
  updated_at: string
}
