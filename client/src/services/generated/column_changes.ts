import type { SemanticChange } from './semantic_change'

export interface ColumnChanges {
  column_asset_id: number
  changes: SemanticChange[]
}
