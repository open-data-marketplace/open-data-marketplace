export interface SqlPhaseOutcome {
  phase: string
  status: "succeeded" | "permission_denied" | "unavailable" | "failed" | "limited" | "disabled"
  records?: number
  matched?: number
  unresolved?: number
  errors?: number
  message?: string | null
  duration_seconds?: number
  context?: Record<string, string | null> | null
}
