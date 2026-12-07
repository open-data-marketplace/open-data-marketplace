export interface DataProductQualitySummary {
  score: string | null
  rag_status: "green" | "amber" | "red" | "unknown"
  total_assets: number
  assessed_assets: number
  unassessed_assets: number
  asset_coverage: string
  coverage: string
  total_checks: number
  passed_checks: number
  warned_checks: number
  failed_checks: number
  error_checks: number
  last_assessed_at: string | null
}
