import type { Criticality } from './criticality'

export interface CDEPatch {
  criticality?: Criticality | null
  justification?: string | null
  business_impact?: string | null
  owner_id?: number | null
  steward_id?: number | null
  review_date?: string | null
}
