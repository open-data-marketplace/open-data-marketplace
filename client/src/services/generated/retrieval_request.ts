import type { SemanticEntityType } from './semantic_entity_type'
import type { SemanticEmbeddingType } from './semantic_embedding_type'
import type { Mode } from './mode'

export interface RetrievalRequest {
  query: string
  entity_types?: SemanticEntityType[] | null
  domain_ids?: number[] | null
  statuses?: string[] | null
  classifications?: string[] | null
  embedding_types?: SemanticEmbeddingType[]
  include_relationship_expansion?: boolean
  relationship_depth?: number
  limit?: number | null
  offset?: number
  minimum_score?: number | null
  search_mode?: Mode | null
}
