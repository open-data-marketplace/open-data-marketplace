import type { ReleaseChange } from './release_change'
import type { DeclarationIssue } from './declaration_issue'

export interface SourceCompatibilityAssessment {
  source_system_id: number
  scan_run_id: number | null
  status: "not_assessed" | "compatible" | "broken" | "unknown"
  findings: ReleaseChange[]
  warnings: DeclarationIssue[]
  created_at: string
}
