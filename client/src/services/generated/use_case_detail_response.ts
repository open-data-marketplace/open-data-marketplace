import type { StrategicImportance } from './strategic_importance'
import type { StrategicDriverCode } from './strategic_driver_code'
import type { UserIdentity } from './user_identity'
import type { UseCaseBusinessTermResponse } from './use_case_business_term_response'
import type { DomainResponse } from './domain_response'

export interface UseCaseDetailResponse {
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
  business_terms: UseCaseBusinessTermResponse[]
  owner: UserIdentity
  domain: DomainResponse
}
