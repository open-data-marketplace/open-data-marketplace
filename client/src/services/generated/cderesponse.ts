import type { Criticality } from './criticality'
import type { CDEStatus } from './cdestatus'
import type { CatalogueSummary } from './catalogue_summary'

export interface CDEResponse {
  id: number
  business_term_id: number
  data_domain_id: number | null
  scope: "ENTERPRISE" | "DOMAIN"
  is_enterprise: boolean
  criticality: Criticality
  justification: string
  business_impact: string | null
  owner_id: number | null
  steward_id: number | null
  status: CDEStatus
  approved_by: number | null
  approved_at: string | null
  retired_by: number | null
  retired_at: string | null
  review_date: string | null
  created_by: number
  row_version: number
  business_term: CatalogueSummary
  data_domain: CatalogueSummary | null
  created_at: string
  updated_at: string
}
