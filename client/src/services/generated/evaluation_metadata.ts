export interface EvaluationMetadata {
  mode?: "current_live"
  evaluation_started_at: string
  evaluation_completed_at: string
  effective_contract_date: string
  effective_contract_timezone?: "UTC"
  snapshot_isolation?: "REPEATABLE READ"
  drilldown_is_fresh_evaluation?: true
}
