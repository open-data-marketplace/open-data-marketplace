import type { DataUseContractRequestOutput } from './data_use_contract_request_output'
import type { AccessRequestSummary } from './access_request_summary'
import type { RequestScopePreview } from './request_scope_preview'

export interface AccessRequestResult {
  id: number
  request_key: string
  state: "review_required" | "submitted"
  information: DataUseContractRequestOutput
  summary: AccessRequestSummary
  contract_id?: number | null
  reference?: string | null
  status?: "proposed" | "approved" | "rejected" | "implemented" | null
  review_url: string
  contract_url?: string | null
  scope_preview?: RequestScopePreview | null
  access_provisioned?: false
}
