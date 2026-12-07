import type { DataQualityTrendPoint } from './data_quality_trend_point'
import type { DataQualityOutcomePoint } from './data_quality_outcome_point'

export interface DataQualityTrend {
  points: DataQualityTrendPoint[]
  outcomes?: DataQualityOutcomePoint[]
}
