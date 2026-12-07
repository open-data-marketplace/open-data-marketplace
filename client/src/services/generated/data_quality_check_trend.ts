import type { DataQualityResultRead } from './data_quality_result_read'

export interface DataQualityCheckTrend {
  check_id: number
  points: DataQualityResultRead[]
}
