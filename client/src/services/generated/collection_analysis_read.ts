import type { CollectionSuggestionRead } from './collection_suggestion_read'

export interface CollectionAnalysisRead {
  id: number
  requester_id: number
  glossary_id: number
  logical_model_id: number
  status: "queued" | "running" | "completed" | "incomplete" | "failed"
  scope_context: Record<string, unknown>
  prompt_version: string
  model_identifier: string
  provider: string
  term_count: number
  concept_count: number
  total_batches: number
  completed_batches: number
  failed_batches: number
  failure_code: string | null
  created_at: string
  updated_at: string
  completed_at: string | null
  suggestions?: CollectionSuggestionRead[]
}
