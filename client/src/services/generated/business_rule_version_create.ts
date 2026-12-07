export interface BusinessRuleVersionCreate {
  name?: string | null
  code?: string | null
  rule_type?: "VALIDATION" | "DERIVATION" | "CALCULATION" | "CLASSIFICATION" | "RELATIONSHIP" | "CONSTRAINT" | "ELIGIBILITY" | "RECONCILIATION" | "TRANSFORMATION" | "OTHER" | null
  data_domain_id?: number | null
  description?: string | null
  expression?: string | null
  expression_language?: string | null
  status?: "draft" | "published" | "retired" | null
  severity?: "low" | "medium" | "high" | "critical" | null
  owner_id?: number | null
  steward_id?: number | null
  change_reason?: string | null
  logical_entity_ids?: number[] | null
  logical_attribute_ids?: number[] | null
  data_quality_check_ids?: number[] | null
}
