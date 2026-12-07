import type { LogicalDiagramCompletenessWarning } from './logical_diagram_completeness_warning'

export interface LogicalDiagramCompleteness {
  is_complete: boolean
  scope: "model" | "one_hop"
  warnings: LogicalDiagramCompletenessWarning[]
}
