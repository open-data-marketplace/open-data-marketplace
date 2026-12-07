import type { SemanticChange } from './semantic_change'
import type { TableChanges } from './table_changes'

export interface ProductChanges {
  data_product_id: number
  changes?: SemanticChange[]
  tables?: TableChanges[]
}
