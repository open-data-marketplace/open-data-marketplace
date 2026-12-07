export interface PhysicalSuggestionRead {
  id: number
  logical_entity_id: number | null
  logical_attribute_id: number | null
  asset_id: number
  reason: string
  logical_context: Record<string, unknown>
  asset_context: Record<string, unknown>
  status: "pending" | "accepted" | "declined"
  reviewer_id: number | null
  decided_at: string | null
}
