import type { AiBusinessTermSuggestion } from './ai_business_term_suggestion'

export interface AiBusinessTermSuggestionsResponse {
  suggestions: AiBusinessTermSuggestion[]
  total_suggestions: number
}
