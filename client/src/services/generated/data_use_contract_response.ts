import type { UseCaseResponse } from './use_case_response'
import type { DataUseContractActivity } from './data_use_contract_activity'
import type { UserIdentity } from './user_identity'
import type { DataUseContractDataProductResponse } from './data_use_contract_data_product_response'

export interface DataUseContractResponse {
  current_revision_id?: number | null
  effective_revision_id?: number | null
  implemented_revision_id?: number | null
  id: number
  status: "proposed" | "approved" | "rejected" | "implemented"
  request_risk?: "low" | "medium" | "high" | null
  deployment_state?: "queued" | "deploying" | "retry_scheduled" | "blocked" | "deployed" | null
  deployment_attempts?: number
  deployment_next_attempt_at?: string | null
  deployment_error?: string | null
  use_case_id: number
  use_case: UseCaseResponse
  use_case_activity_id: number
  use_case_activity: DataUseContractActivity
  purpose: string
  justification: string
  start_date: string
  end_date: string | null
  requested_by_user_id: number | null
  requested_by: UserIdentity | null
  requested_by_agent_id?: number | null
  requested_by_agent_name?: string | null
  data_products: DataUseContractDataProductResponse[]
  created_at: string
  updated_at: string
}
