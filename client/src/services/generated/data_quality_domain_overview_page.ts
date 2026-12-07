import type { DataQualityDomainOverviewItem } from './data_quality_domain_overview_item'
import type { DataQualityDomainOverviewSummary } from './data_quality_domain_overview_summary'

export interface DataQualityDomainOverviewPage {
  items: DataQualityDomainOverviewItem[]
  total: number
  offset: number
  limit: number
  summary: DataQualityDomainOverviewSummary
}
