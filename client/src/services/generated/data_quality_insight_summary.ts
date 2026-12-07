export interface DataQualityInsightSummary {
  total_entities_evaluated: number
  findings: number
  coverage_gaps: number
  quality_risks: number
  entities_without_assets?: number
  entities_with_checks_without_valid_results?: number
  partial_coverage?: number
}
