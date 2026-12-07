import type { ClassificationTargetType } from './classification_target_type'

export interface AssignmentCreate {
  target_type: ClassificationTargetType
  target_id: number
  classification_id: number
}
