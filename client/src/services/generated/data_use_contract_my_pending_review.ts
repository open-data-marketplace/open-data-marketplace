import type { DataUseContractOverviewUseCase } from './data_use_contract_overview_use_case'
import type { DataUseContractPendingReviewProduct } from './data_use_contract_pending_review_product'
import type { DataUseContractOverviewUser } from './data_use_contract_overview_user'

export interface DataUseContractMyPendingReview {
  current_revision_id?: number | null
  approval_id: number
  task_type?: "data-use-contract-approval"
  contract_id: number
  reference: string
  use_case: DataUseContractOverviewUseCase
  use_case_activity_name?: string | null
  data_product: DataUseContractPendingReviewProduct
  submitted_by: DataUseContractOverviewUser
  submitted_at: string
  start_date: string
  purpose: string
  justification: string
  days_pending: number
  approval_status?: "pending"
}
