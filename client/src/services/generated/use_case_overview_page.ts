import type { UseCaseOverviewItem } from './use_case_overview_item'
import type { PortfolioSummary } from './portfolio_summary'

export interface UseCaseOverviewPage {
  items: UseCaseOverviewItem[]
  total: number
  summary: PortfolioSummary
  offset: number
  limit: number
}
