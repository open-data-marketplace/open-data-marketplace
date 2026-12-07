import type { AssetReference } from './asset_reference'
import type { AssetRead } from './asset_read'

export interface DataQualityOverviewItem {
  asset: AssetReference
  asset_record: AssetRead
  score: string | null
  rag_status: "green" | "amber" | "red" | "unknown"
  coverage: string | null
  assessed_at: string | null
  total_checks: number
  active_checks: number
  evaluated_checks: number
  passed_checks: number
  warned_checks: number
  failed_checks: number
  error_checks: number
  last_execution_at: string | null
}
