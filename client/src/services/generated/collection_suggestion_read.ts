export interface CollectionSuggestionRead {
  id: number
  business_term_id: number
  logical_entity_id: number | null
  logical_attribute_id: number | null
  reason: string
  term_context: Record<string, unknown>
  logical_context: Record<string, unknown>
  status: "pending" | "accepted" | "declined"
  reviewer_id: number | null
  decided_at: string | null
}
