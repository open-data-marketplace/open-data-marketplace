export interface StarterRelationshipResult {
  key: string
  relationship_type_id: number
  outcome: "created" | "existing_active" | "existing_retired"
}
