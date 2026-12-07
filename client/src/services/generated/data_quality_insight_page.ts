import type { DataQualityInsightSummary } from './data_quality_insight_summary'
import type { DataQualityInsightItem } from './data_quality_insight_item'
import type { DataQualityInsightPagination } from './data_quality_insight_pagination'

export interface DataQualityInsightPage {
  summary: DataQualityInsightSummary
  items: DataQualityInsightItem[]
  pagination: DataQualityInsightPagination
  limitations: string[]
}
