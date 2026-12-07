import type { PublicationReleaseSummary } from './publication_release_summary'

export interface PublicationReleaseSummaryPage {
  items: PublicationReleaseSummary[]
  total: number
  offset: number
  limit: number
}
