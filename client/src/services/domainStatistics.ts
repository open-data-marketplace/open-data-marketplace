import { request } from './auth'
import type { DomainStatisticsOverview } from './generated/domain_statistics_overview'

// Read the complete administrator inventory with the existing authenticated browser session.
export const getDomainStatistics = () =>
  request<DomainStatisticsOverview>('/admin/domain-statistics', 'GET')
