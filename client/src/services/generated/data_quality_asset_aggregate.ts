import type { DataQualityScoreSummary } from './data_quality_score_summary'
import type { DataQualityAssetContribution } from './data_quality_asset_contribution'

export interface DataQualityAssetAggregate {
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
  asset_id: number
  aggregation_type: "direct" | "aggregated"
  direct: DataQualityScoreSummary
  descendant_assets: number
  contributing_assets: number
  contributing_descendant_assets: number
  assets: DataQualityAssetContribution[]
  offset: number
  limit: number
}
