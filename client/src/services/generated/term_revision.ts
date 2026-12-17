import type { TermProperty } from './term_property'

export interface TermRevision {
  kind?: 'business_term' | 'business_object' | 'business_attribute'
  is_context_only?: boolean
  id: number
  business_term_id: number
  revision_number: number
  parent_revision_id: number | null
  name: string
  state: 'draft' | 'published' | 'superseded' | 'discarded'
  change_reason: string | null
  created_by_id: number | null
  creator_application_id?: number | null
  creator_agent_id?: number | null
  publisher_application_id?: number | null
  publisher_agent_id?: number | null
  created_at: string
  published_by_id: number | null
  published_at: string | null
  definition: string
  properties: TermProperty[]
}
