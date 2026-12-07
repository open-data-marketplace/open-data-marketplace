import type { DataUseContractOverviewUseCase } from './data_use_contract_overview_use_case'
import type { DataUseContractPendingReviewProduct } from './data_use_contract_pending_review_product'

export interface DataUseContractMyCompletedReview {
  approval_id: number
  task_type?: "data-use-contract-approval"
  contract_id: number
  reference: string
  use_case: DataUseContractOverviewUseCase
  data_product: DataUseContractPendingReviewProduct
  approval_status: "approved" | "rejected"
  decision_date: string | null
}
