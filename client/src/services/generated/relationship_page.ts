import type { RelationshipResponse } from './relationship_response'

export interface RelationshipPage {
  items: RelationshipResponse[]
  total: number
  offset: number
  limit: number
}
