import type { ProductChanges } from './product_changes'
import type { SemanticChange } from './semantic_change'

export interface RevisionComparison {
  from_revision_id: number | null
  to_revision_id: number
  complete: boolean
  products: ProductChanges[]
  shared_changes: SemanticChange[]
  limitations?: string[]
}
