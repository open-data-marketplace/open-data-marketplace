export interface DataQualityOverviewSummary {
  total_assets: number
  monitored_assets: number
  assessed_assets: number
  unassessed_assets: number
  total_active_checks: number
  green_assets: number
  amber_assets: number
  red_assets: number
  unknown_assets: number
  average_score: string | null
  average_coverage: string | null
}
