import type { ClassificationTargetType } from './classification_target_type'

export interface ClassificationTargetSummary {
  target_type: ClassificationTargetType
  target_id: number
  target_name?: string | null
  asset_type?: string | null
}
