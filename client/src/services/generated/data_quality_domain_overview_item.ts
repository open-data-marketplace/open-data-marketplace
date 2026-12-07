export interface DataQualityDomainOverviewItem {
  domain_id: number
  domain_name: string
  description: string
  icon: string | null
  score: string | null
  rag_status: "green" | "amber" | "red" | "unknown"
  coverage: string
  asset_coverage: string
  total_assets: number
  monitored_assets?: number
  assessed_assets: number
  unassessed_assets: number
  unknown_assessments: number
  total_active_checks: number
  passed_checks: number
  warned_checks: number
  failed_checks: number
  error_checks: number
  missing_checks: number
  assessed_at: string | null
}
