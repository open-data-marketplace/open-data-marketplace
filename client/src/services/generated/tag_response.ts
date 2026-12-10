import type { SourceTagValue } from './source_tag_value'

export interface TagResponse {
  name: string
  slug: string
  description?: string | null
  color?: string | null
  is_active?: boolean
  id: number
  manually_assigned?: boolean | null
  source_assignments?: SourceTagValue[]
  created_at: string
  updated_at: string
}
