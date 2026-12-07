import type { ProductReviewHistoryScore } from './product_review_history_score'

export interface ProductReviewHistoryRow {
  id: number
  product_revision: string
  product_status: string
  published_version: string | null
  status: "queued" | "running" | "completed" | "failed"
  average_score: number | null
  completed_at: string | null
  dimensions_completed: number
  provisional: boolean
  scores: Record<string, ProductReviewHistoryScore>
}
