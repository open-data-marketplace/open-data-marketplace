import type { StrategicImportance } from './strategic_importance'
import type { StrategicDriverCode } from './strategic_driver_code'
import type { UserIdentity } from './user_identity'

export interface UseCaseResponse {
  strategic_importance?: StrategicImportance | null
  strategic_drivers?: StrategicDriverCode[]
  strategic_justification?: string | null
  strategic_assessed_at?: string | null
  strategic_assessed_by_user_id?: number | null
  strategic_assessed_by?: UserIdentity | null
  id: number
  name: string
  description: string
  business_objective: string
  type: "offensive" | "defensive"
  use_case_owner_id: number
  domain_id: number
  status: "proposed" | "active" | "retired"
  created_at: string
  updated_at: string
}
