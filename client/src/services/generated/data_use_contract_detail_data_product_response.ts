import type { UserIdentity } from './user_identity'
import type { DataProductResponse } from './data_product_response'
import type { DataUseContractOverviewDomain } from './data_use_contract_overview_domain'

export interface DataUseContractDetailDataProductResponse {
  decision_revision_id?: number | null
  approved_scope_hash?: string | null
  approval_status: "pending" | "approved" | "rejected"
  approval_comment: string | null
  approved_or_rejected_at: string | null
  decision_actor_user_id: number | null
  decision_actor: UserIdentity | null
  is_admin_override: boolean
  id: number
  data_use_contract_id: number
  data_product_id: number
  data_product: DataProductResponse
  data_product_owner_id: number
  data_product_owner: UserIdentity
  created_at: string
  updated_at: string
  can_edit_scope?: boolean
  can_review?: boolean
  can_admin_approve?: boolean
  domain: DataUseContractOverviewDomain
}
