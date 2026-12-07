import type { DataUseContractMyPendingReview } from './data_use_contract_my_pending_review'

export interface DataUseContractPendingReviewPage {
  items: DataUseContractMyPendingReview[]
  total: number
  page: number
  page_size: number
  total_pages: number
}
