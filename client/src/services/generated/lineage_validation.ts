import type { LineageImportSummary } from './lineage_import_summary'
import type { LineageIssue } from './lineage_issue'
import type { LineageResolution } from './lineage_resolution'
import type { LineageDocument } from './lineage_document'

export interface LineageValidation {
  valid?: boolean
  summary?: LineageImportSummary
  issues?: LineageIssue[]
  resolutions?: LineageResolution[]
  document?: LineageDocument | null
  import_id?: string | null
}
