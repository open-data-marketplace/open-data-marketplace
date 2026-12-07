import type { Criticality } from './criticality'

export interface CDECreate {
  business_term_id: number
  data_domain_id?: number | null
  criticality: Criticality
  justification: string
  business_impact?: string | null
  owner_id?: number | null
  steward_id?: number | null
  review_date?: string | null
}
