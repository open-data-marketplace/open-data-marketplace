import type { ImportTransformation } from './import_transformation'
import type { ImportColumnMapping } from './import_column_mapping'

export interface ImportRelation {
  from: string
  to: string
  type?: "data_flow"
  transformation?: ImportTransformation | null
  columnMappings?: ImportColumnMapping[]
}
