import type { StarterRelationshipResult } from './starter_relationship_result'

export interface StarterRelationshipResponse {
  results: StarterRelationshipResult[]
  created_count: number
  skipped_count: number
}
