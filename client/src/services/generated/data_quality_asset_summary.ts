import type { AssetReference } from './asset_reference'
import type { DataQualityAssessmentRead } from './data_quality_assessment_read'
import type { DataQualityCheckRead } from './data_quality_check_read'

export interface DataQualityAssetSummary {
  asset: AssetReference
  assessment: DataQualityAssessmentRead | null
  latest_execution_at: string | null
  checks: DataQualityCheckRead[]
  check_count: number
}
