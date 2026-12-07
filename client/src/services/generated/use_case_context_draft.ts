import type { StrategicImportance } from './strategic_importance'
import type { StrategicDriverCode } from './strategic_driver_code'

export interface UseCaseContextDraft {
  strategic_importance?: StrategicImportance | null
  strategic_drivers?: StrategicDriverCode[]
  strategic_justification?: string | null
  name: string
  description: string
  business_objective: string
}
