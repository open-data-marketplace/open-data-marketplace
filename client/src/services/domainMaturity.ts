import { request } from './auth'
import type { DomainMaturitySummary } from './generated/domain_maturity_summary'
import type { DomainMaturityMetric } from './generated/domain_maturity_metric'
import type { DomainMaturityRecords } from './generated/domain_maturity_records'

export type { DomainMaturityMetric }
// Domain-local reads use catalogue visibility; enterprise maturity retains its own access gate.
export const getDomainMaturity = (domainId: number) =>
  request<DomainMaturitySummary>(`/domains/${domainId}/maturity-summary`, 'GET')
export const getDomainMaturityRecords = (
  domainId: number,
  key: DomainMaturityMetric['key'],
  offset: number,
) =>
  request<DomainMaturityRecords>(
    `/domains/${domainId}/maturity/${key}/records?offset=${offset}&limit=10`,
    'GET',
  )
