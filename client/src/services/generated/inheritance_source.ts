import type { ClassificationTargetType } from './classification_target_type'
import type { EffectiveLevel } from './effective_level'
import type { ClassificationTargetSummary } from './classification_target_summary'

export interface InheritanceSource {
  target_type: ClassificationTargetType
  target_id: number
  target_name?: string | null
  asset_type?: string | null
  classification: EffectiveLevel
  path: ClassificationTargetSummary[]
}
