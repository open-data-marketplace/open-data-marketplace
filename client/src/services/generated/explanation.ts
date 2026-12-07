import type { Source } from './source'
import type { SemanticEmbeddingType } from './semantic_embedding_type'
import type { RelationshipEvidence } from './relationship_evidence'

export interface Explanation {
  matched_sources: Source[]
  matched_embedding_types: SemanticEmbeddingType[]
  exact_match_fields: string[]
  matched_relationships: RelationshipEvidence[]
  summary_reasons: string[]
}
