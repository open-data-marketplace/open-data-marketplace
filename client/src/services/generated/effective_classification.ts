import type { ClassificationTargetType } from './classification_target_type'
import type { EffectiveLevel } from './effective_level'
import type { InheritanceSource } from './inheritance_source'

export interface EffectiveClassification {
  target_type: ClassificationTargetType
  target_id: number
  direct_classification: EffectiveLevel | null
  direct_assignment_id: number | null
  effective_classification: EffectiveLevel
  is_inherited: boolean
  inherited_from: InheritanceSource[]
  sources_redacted?: boolean
  sources_truncated?: boolean
}
