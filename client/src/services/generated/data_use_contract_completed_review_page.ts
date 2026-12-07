import type { DataUseContractMyCompletedReview } from './data_use_contract_my_completed_review'

export interface DataUseContractCompletedReviewPage {
  items: DataUseContractMyCompletedReview[]
  total: number
  page: number
  page_size: number
  total_pages: number
}
