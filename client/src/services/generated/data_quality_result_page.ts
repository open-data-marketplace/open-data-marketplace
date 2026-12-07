import type { DataQualityResultRead } from './data_quality_result_read'

export interface DataQualityResultPage {
  items: DataQualityResultRead[]
  total: number
  offset: number
  limit: number
}
