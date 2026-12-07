import type { DataUseContractCreate } from './data_use_contract_create'
import type { AccessRequestSummary } from './access_request_summary'

export interface AccessRequestResult {
  id: number
  request_key: string
  state: "review_required" | "submitted"
  information: DataUseContractCreate
  summary: AccessRequestSummary
  contract_id?: number | null
  reference?: string | null
  status?: "proposed" | "approved" | "rejected" | "implemented" | null
  review_url: string
  contract_url?: string | null
  access_provisioned?: false
}
