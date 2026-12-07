import type { DataUseContractOverviewUser } from './data_use_contract_overview_user'

export interface DataUseContractPendingReview {
  data_product_id: number
  data_product_name: string
  data_product_owner: DataUseContractOverviewUser
}
