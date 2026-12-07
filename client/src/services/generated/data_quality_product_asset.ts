import type { AssetReference } from './asset_reference'

export interface DataQualityProductAsset {
  asset: AssetReference
  score: string | null
  rag_status: "green" | "amber" | "red" | "unknown"
  coverage: string | null
  critical_failure: boolean
  total_checks: number
  passed_checks: number
  warned_checks: number
  failed_checks: number
  error_checks: number
  missing_checks: number
  assessed_at: string | null
  latest_execution_at: string | null
}
