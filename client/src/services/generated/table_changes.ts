import type { SemanticChange } from './semantic_change'
import type { ColumnChanges } from './column_changes'

export interface TableChanges {
  table_asset_id: number
  changes?: SemanticChange[]
  columns?: ColumnChanges[]
}
