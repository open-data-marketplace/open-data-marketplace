import type { BusinessValueEvidence } from './business_value_evidence'

export interface UseCaseValueItem {
  use_case_id: number
  use_case_name: string
  use_case_url: string
  use_case_status: string
  data_domain_id: number
  data_domain_name: string
  use_case_owner_id: number
  finding_type: "no_business_value_evidence" | "incomplete_business_value_evidence" | "below_minimum_meaningful_business_values"
  business_value_count: number
  meaningful_business_value_count: number
  required_meaningful_business_values: number
  evidence: BusinessValueEvidence[]
  evidence_truncated: boolean
  reason: string
  recommendation: string
}
