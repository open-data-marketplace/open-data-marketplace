import type { TermRelationshipReference } from './term_relationship_reference'

export interface TermRelationshipChanges {
  available: boolean
  unavailable_reason?: string | null
  added?: TermRelationshipReference[]
  removed?: TermRelationshipReference[]
}
