import type { ClassificationTargetType } from './classification_target_type'
import type { EffectiveLevel } from './effective_level'

export interface ClassificationPropagationSummary {
  target_type: ClassificationTargetType
  target_id: number
  classification: EffectiveLevel
  total: number
  counts_by_type: Record<string, number>
}
