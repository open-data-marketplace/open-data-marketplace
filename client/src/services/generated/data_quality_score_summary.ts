export interface DataQualityScoreSummary {
  score: string | null
  coverage: string
  rag_status: "green" | "amber" | "red" | "unknown"
  total_checks: number
  passed_checks: number
  warned_checks: number
  failed_checks: number
  error_checks: number
  missing_checks: number
  latest_execution_at: string | null
  critical_failure: boolean
}
