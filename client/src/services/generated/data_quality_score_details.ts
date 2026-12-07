import type { AssetReference } from './asset_reference'
import type { DataQualityScoreCheck } from './data_quality_score_check'

export interface DataQualityScoreDetails {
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
  asset: AssetReference
  scope?: "direct"
  checks: DataQualityScoreCheck[]
  offset: number
  limit: number
}
