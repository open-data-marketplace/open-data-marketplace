export interface ProductReviewCriterion {
  id: string
  assessment: "assessed" | "partial" | "unavailable" | "inapplicable"
  score: number | null
  finding: string
}
