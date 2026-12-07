import type { StrategicImportance } from './strategic_importance'
import type { StrategicDriverCode } from './strategic_driver_code'

export interface UseCaseWrite {
  strategic_importance?: StrategicImportance | null
  strategic_drivers?: StrategicDriverCode[]
  strategic_justification?: string | null
  name: string
  description: string
  business_objective: string
  type: "offensive" | "defensive"
  use_case_owner_id: number
  domain_id: number
  status?: "proposed" | "active" | "retired"
  business_term_ids?: number[]
}
