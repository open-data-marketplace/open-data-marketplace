export interface BusinessRuleCreate {
  rule_key: string
  name: string
  code: string
  rule_type: "VALIDATION" | "DERIVATION" | "CALCULATION" | "CLASSIFICATION" | "RELATIONSHIP" | "CONSTRAINT" | "ELIGIBILITY" | "RECONCILIATION" | "TRANSFORMATION" | "OTHER"
  data_domain_id: number
  description?: string | null
  expression?: string | null
  expression_language?: string | null
  status?: "draft" | "published" | "retired"
  severity?: "low" | "medium" | "high" | "critical"
  owner_id?: number | null
  steward_id?: number | null
  change_reason?: string | null
  logical_entity_ids?: number[]
  logical_attribute_ids?: number[]
  data_quality_check_ids?: number[]
}
