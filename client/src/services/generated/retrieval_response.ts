import type { Mode } from './mode'
import type { RetrievalResult } from './retrieval_result'

export interface RetrievalResponse {
  query: string
  mode: Mode
  results: RetrievalResult[]
  total_candidates_considered?: number | null
  returned_count: number
  degraded: boolean
  warnings: string[]
  scoring_policy_version: string
  model_id?: string | null
  model_revision?: string | null
  preprocessing_version?: string | null
  elapsed_ms: number
  stage_elapsed_ms?: Record<string, number>
}
