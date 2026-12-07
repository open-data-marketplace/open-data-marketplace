import type { DataQualityCheckTrend } from './data_quality_check_trend'

export interface DataQualityCheckTrends {
  days: number
  items: DataQualityCheckTrend[]
}
