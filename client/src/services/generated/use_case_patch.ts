import type { StrategicImportance } from './strategic_importance'
import type { StrategicDriverCode } from './strategic_driver_code'

export interface UseCasePatch {
  strategic_importance?: StrategicImportance | null
  strategic_drivers?: StrategicDriverCode[] | null
  strategic_justification?: string | null
  name?: string | null
  description?: string | null
  business_objective?: string | null
  type?: "offensive" | "defensive" | null
  use_case_owner_id?: number | null
  domain_id?: number | null
  status?: "proposed" | "active" | "retired" | null
  business_term_ids?: number[] | null
}
