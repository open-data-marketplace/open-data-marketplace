import type { ProductReviewSummary } from './product_review_summary'
import type { ProductReviewHistoryRow } from './product_review_history_row'
import type { ProductReviewDimension } from './product_review_dimension'

export interface ProductReviewPage {
  product_name: string
  product_revision: string
  latest_submission: ProductReviewSummary | null
  latest_completed: ProductReviewSummary | null
  history: ProductReviewHistoryRow[]
  total: number
  selected: ProductReviewSummary | null
  dimensions: ProductReviewDimension[]
  can_retry: boolean
}
