import type { ClassificationTargetType } from './classification_target_type'
import type { ClassificationResponse } from './classification_response'

export interface AssignmentResponse {
  target_type: ClassificationTargetType
  target_id: number
  id: number
  classification_id: number
  classification: ClassificationResponse
  created_by: number
  row_version: number
  created_at: string
  updated_at: string
}
