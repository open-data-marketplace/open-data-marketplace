import type { SemanticEntityType } from './semantic_entity_type'

export interface RelationshipEvidence {
  source_entity_type: SemanticEntityType
  source_entity_id: number
  relationship_type: string
  direction: "outgoing" | "incoming"
  seed_rank: number
  path_length?: 1
  weight: number
}
