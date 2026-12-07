import type { FieldChange } from './field_change'
import type { ImportIssue } from './import_issue'

export interface RowResult {
  id: number
  row_number: number
  outcome: "new" | "updated" | "unchanged" | "invalid" | "conflict"
  term_id?: number | null
  owner_id?: number | null
  original: Record<string, string | null>
  values: Record<string, string | null>
  changes?: FieldChange[]
  issues?: ImportIssue[]
}
