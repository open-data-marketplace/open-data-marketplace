import type { DataQualityAssessmentRead } from './data_quality_assessment_read'

export interface DataQualityAssessmentPage {
  items: DataQualityAssessmentRead[]
  total: number
  offset: number
  limit: number
}
