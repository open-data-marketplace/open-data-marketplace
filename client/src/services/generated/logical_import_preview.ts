import type { LogicalImportChange } from './logical_import_change'

export interface LogicalImportPreview {
  preview_token?: string | null
  changes: LogicalImportChange[]
  warnings: string[]
  errors: string[]
  added: number
  updated: number
  removed: number
  retained: number
  status?: "published"
}
