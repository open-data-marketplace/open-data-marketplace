export interface ScoreBreakdown {
  vector_core_contribution: number
  vector_context_contribution: number
  keyword_contribution: number
  exact_match_contribution: number
  metadata_contribution: number
  relationship_contribution: number
  final_score: number
  scoring_policy_version: string
}
