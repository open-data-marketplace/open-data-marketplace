import type { DomainMaturityRecord } from './domain_maturity_record'

export interface DomainMaturityRecords {
  items: DomainMaturityRecord[]
  total: number
  offset: number
  limit: number
}
