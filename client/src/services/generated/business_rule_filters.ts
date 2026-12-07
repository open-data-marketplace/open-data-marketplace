// OpenAPI query: /business-rules
export interface BusinessRuleFilters {
  search?: string
  status?: "draft" | "published" | "retired" | null
  rule_type?: "VALIDATION" | "DERIVATION" | "CALCULATION" | "CLASSIFICATION" | "RELATIONSHIP" | "CONSTRAINT" | "ELIGIBILITY" | "RECONCILIATION" | "TRANSFORMATION" | "OTHER" | null
  severity?: "low" | "medium" | "high" | "critical" | null
  data_domain_id?: number | null
  data_domain_ids?: number[]
  owner_id?: number | null
  steward_id?: number | null
  has_logical_entities?: boolean | null
  has_logical_attributes?: boolean | null
  has_data_quality_checks?: boolean | null
  sort_by?: "name" | "code" | "version" | "status" | "severity" | "created_at" | "updated_at"
  sort_direction?: "asc" | "desc"
  offset?: number
  limit?: number
}
