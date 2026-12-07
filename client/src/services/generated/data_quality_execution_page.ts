import type { DataQualityExecutionRead } from './data_quality_execution_read'

export interface DataQualityExecutionPage {
  items: DataQualityExecutionRead[]
  total: number
  offset: number
  limit: number
}
