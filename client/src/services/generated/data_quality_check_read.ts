import type { AssetReference } from './asset_reference'
import type { DataQualityResultRead } from './data_quality_result_read'

export interface DataQualityCheckRead {
  id: number
  asset_id: number
  name: string
  description: string | null
  check_type: string | null
  provider: string
  external_instance: string | null
  external_check_id: string | null
  external_url: string | null
  definition: string | null
  severity: "low" | "medium" | "high" | "critical"
  weight: string
  status: "active" | "inactive" | "deprecated"
  freshness_interval_hours: number | null
  created_at: string
  updated_at: string
  asset?: AssetReference | null
  latest_result?: DataQualityResultRead | null
  current_outcome?: "pass" | "warn" | "fail" | "error" | "not_evaluated" | null
  score?: string | null
  asset_qualified_name?: string | null
}
