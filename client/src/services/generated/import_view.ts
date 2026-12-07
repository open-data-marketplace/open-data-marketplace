import type { ImportSummary } from './import_summary'
import type { RowResult } from './row_result'
import type { CommitResult } from './commit_result'

export interface ImportView {
  id: string
  glossary_id: number
  uploaded_by: number
  filename: string
  status: "ready" | "invalid" | "committed"
  uploaded_at: string
  expires_at: string
  committed_at: string | null
  row_version: number
  summary: ImportSummary
  rows: RowResult[]
  offset: number
  limit: number
  commit_result?: CommitResult | null
}
