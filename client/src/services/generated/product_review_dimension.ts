import type { ProductReviewCriterion } from './product_review_criterion'

export interface ProductReviewDimension {
  dimension: string
  score: number
  motivation: string
  confidence: "high" | "medium" | "low"
  provisional: boolean
  criteria: ProductReviewCriterion[]
  evidence_gaps: string[]
  suggested_improvements: string[]
}
