export interface BusinessRuleListItem {
  created_at: string
  updated_at: string
  id: number
  rule_key: string
  version: number
  name: string
  code: string
  description: string | null
  rule_type: "VALIDATION" | "DERIVATION" | "CALCULATION" | "CLASSIFICATION" | "RELATIONSHIP" | "CONSTRAINT" | "ELIGIBILITY" | "RECONCILIATION" | "TRANSFORMATION" | "OTHER"
  status: "draft" | "published" | "retired"
  severity: "low" | "medium" | "high" | "critical"
  data_domain_id: number
  data_domain_name: string
  owner_id: number | null
  owner_name: string | null
  steward_id: number | null
  steward_name: string | null
  logical_entity_count: number
  logical_attribute_count: number
  data_quality_check_count: number
  can_delete?: boolean
}
