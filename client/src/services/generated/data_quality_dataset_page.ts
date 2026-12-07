import type { DataQualityDatasetRead } from './data_quality_dataset_read'
import type { DataQualityDatasetSummary } from './data_quality_dataset_summary'

export interface DataQualityDatasetPage {
  items: DataQualityDatasetRead[]
  total: number
  offset: number
  limit: number
  summary: DataQualityDatasetSummary
}
