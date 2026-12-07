export interface AiBusinessTermSuggestion {
  term: string
  definition: string
  source_excerpt?: string | null
  kind?: "business_term" | "business_object" | "business_attribute"
  duplicate_status: "new" | "possible_duplicate"
}
