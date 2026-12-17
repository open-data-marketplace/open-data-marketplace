import type { RevisionEditor } from './revision_editor'

export interface ComparedRevision {
  id: number
  is_context_only?: boolean
  revision_number: number
  state: 'draft' | 'published' | 'superseded' | 'discarded'
  name: string
  change_reason: string | null
  created_at: string
  created_by: RevisionEditor | null
  creator_application_id?: number | null
  creator_agent_id?: number | null
  published_at: string | null
}
