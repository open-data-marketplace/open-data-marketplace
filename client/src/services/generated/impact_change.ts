import type { ClassificationTargetType } from './classification_target_type'
import type { EffectiveLevel } from './effective_level'

export interface ImpactChange {
  target_type: ClassificationTargetType
  target_id: number
  target_name?: string | null
  asset_type?: string | null
  previous: EffectiveLevel
  proposed: EffectiveLevel
}
