export interface DataQualityAssessmentRead {
  id: number
  asset_id: number
  score: string | null
  coverage: string
  rag_status: "green" | "amber" | "red" | "unknown"
  total_checks: number
  passed_checks: number
  warned_checks: number
  failed_checks: number
  error_checks: number
  missing_checks: number
  record_status: "current" | "archived"
  policy_version: string
  assessed_at: string
  created_at: string
}
