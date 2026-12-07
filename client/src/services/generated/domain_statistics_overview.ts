import type { DomainStatisticsCounts } from './domain_statistics_counts'
import type { DomainStatisticsRow } from './domain_statistics_row'

export interface DomainStatisticsOverview {
  checked_at: string
  totals: DomainStatisticsCounts
  domains: DomainStatisticsRow[]
}
