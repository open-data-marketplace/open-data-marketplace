export interface IssueSummary {
  total: number
  by_status: Record<string, number>
  by_closure_outcome: Record<string, number>
  blocked: number
  overdue: number
  unassigned: number
  awaiting_verification: number
}
