import type { DataQualityOverviewItem } from './data_quality_overview_item'
import type { DataQualityOverviewSummary } from './data_quality_overview_summary'

export interface DataQualityOverviewPage {
  items: DataQualityOverviewItem[]
  total: number
  offset: number
  limit: number
  summary: DataQualityOverviewSummary
}
