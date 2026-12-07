export interface Glossary {
  is_collection?: boolean
  name: string
  description: string
  domain_id: number
  glossary_owner_id: number
  status?: "public" | "private"
  glossary_parent_id?: number | null
  allow_incoming_cross_glossary_relationships: boolean
  allow_outgoing_cross_glossary_relationships: boolean
  id: number
}
