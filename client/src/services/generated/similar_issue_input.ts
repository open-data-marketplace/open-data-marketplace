export interface SimilarIssueInput {
  issue_id?: number | null
  description?: string | null
  title?: string | null
  observed_outcome?: string | null
  expected_outcome?: string | null
  business_impact?: string | null
  category?: "QUALITY" | "COVERAGE" | "SEMANTICS" | "GOVERNANCE" | "PRODUCT_CONTRACT" | "ACCESS" | null
  quality_dimension?: string | null
  data_domain_id?: number | null
  subject_type?: "asset" | "data_product" | "business_term" | "glossary" | "data_domain" | "application_domain" | "source_system" | "use_case" | "data_use_contract" | null
  subject_id?: number | null
  statuses?: ("NEW" | "TRIAGE" | "PLANNED" | "IN_PROGRESS" | "VERIFICATION" | "CLOSED")[] | null
  include_closed?: boolean
  limit?: number
  minimum_score?: number
}
