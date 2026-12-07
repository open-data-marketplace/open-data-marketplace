export interface DataQualityOutcomePoint {
  date: string
  passed_checks?: number
  warned_checks?: number
  failed_checks?: number
  error_checks?: number
  missing_checks?: number
}
