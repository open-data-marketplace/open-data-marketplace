import type { DataQualityScoreSummary } from './data_quality_score_summary'

export interface DataQualityAssetContribution {
  asset_id: number
  name: string
  asset_type_name: string
  quality: DataQualityScoreSummary
}
