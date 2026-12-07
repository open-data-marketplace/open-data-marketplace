export interface PlanningPatch {
  expected_version: number
  severity?: "low" | "medium" | "high" | "critical" | null
  priority?: "low" | "medium" | "high" | "critical" | null
  target_at?: string | null
}
