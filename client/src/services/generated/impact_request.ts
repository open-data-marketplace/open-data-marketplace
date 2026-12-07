import type { ClassificationTargetType } from './classification_target_type'

export interface ImpactRequest {
  target_type: ClassificationTargetType
  target_id: number
  classification_id: number | null
  sample_limit?: number
}
