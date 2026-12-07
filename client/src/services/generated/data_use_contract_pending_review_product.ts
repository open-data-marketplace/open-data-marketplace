import type { DataUseContractOverviewDomain } from './data_use_contract_overview_domain'

export interface DataUseContractPendingReviewProduct {
  id: number
  name: string
  icon: string | null
  domain: DataUseContractOverviewDomain
}
