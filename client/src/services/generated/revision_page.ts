import type { RevisionResponse } from './revision_response'

export interface RevisionPage {
  items: RevisionResponse[]
  total: number
  offset: number
  limit: number
}
