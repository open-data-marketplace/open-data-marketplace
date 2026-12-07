export interface SuggestionRead {
  id: number
  business_term_id: number
  asset_id: number
  reason: string
  term_context: Record<string, unknown>
  asset_context: Record<string, unknown>
  status: "pending" | "accepted" | "declined"
  reviewer_id: number | null
  decided_at: string | null
}
