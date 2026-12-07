import type { DataQualityResultRead } from './data_quality_result_read'

export interface DataQualityScoreCheck {
  id: number
  name: string
  outcome: "fail" | "warn" | "error" | "pass" | "not_evaluated"
  weight: string
  severity: "low" | "medium" | "high" | "critical"
  result: DataQualityResultRead | null
}
