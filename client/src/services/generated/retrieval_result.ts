import type { SemanticEntityType } from './semantic_entity_type'
import type { DomainSummary } from './domain_summary'
import type { ScoreBreakdown } from './score_breakdown'
import type { Explanation } from './explanation'
import type { SemanticEmbeddingType } from './semantic_embedding_type'

export interface RetrievalResult {
  entity_type: SemanticEntityType
  entity_id: number
  name: string
  description: string | null
  domain: DomainSummary | null
  status: string
  classification?: null
  url?: string | null
  score: number
  score_breakdown: ScoreBreakdown | null
  explanation: Explanation
  matched_embedding_types: SemanticEmbeddingType[]
  relationship_only: boolean
}
