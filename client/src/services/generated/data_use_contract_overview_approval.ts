import type { DataUseContractOverviewUser } from './data_use_contract_overview_user'

export interface DataUseContractOverviewApproval {
  data_product_id: number
  data_product_name: string
  owner: DataUseContractOverviewUser
  status: "pending" | "approved" | "rejected"
  decided_at?: string | null
  reapproval_required?: boolean
}
