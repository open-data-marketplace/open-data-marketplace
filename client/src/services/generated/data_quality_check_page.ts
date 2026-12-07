import type { DataQualityCheckRead } from './data_quality_check_read'
import type { DataQualityCheckSummary } from './data_quality_check_summary'

export interface DataQualityCheckPage {
  items: DataQualityCheckRead[]
  total: number
  offset: number
  limit: number
  summary?: DataQualityCheckSummary
  check_types?: string[]
}
