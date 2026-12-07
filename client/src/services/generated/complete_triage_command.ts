import type { SubjectWrite } from './subject_write'

export interface CompleteTriageCommand {
  expected_version: number
  category: "QUALITY" | "COVERAGE" | "SEMANTICS" | "GOVERNANCE" | "PRODUCT_CONTRACT" | "ACCESS"
  quality_dimension: "COMPLETENESS" | "ACCURACY" | "CONSISTENCY" | "VALIDITY" | "TIMELINESS" | "UNIQUENESS" | "INTEGRITY" | "AVAILABILITY" | "OTHER"
  non_quality_issue_type?: "BUSINESS_TERM" | "DATA_ASSET" | "DATA_PRODUCT" | "DATA_USE" | "METADATA" | "OWNERSHIP" | "ACCESS" | "OTHER" | null
  related_issue_id?: number | null
  description: string
  observed_outcome: string
  expected_state: string
  business_impact: string
  severity: "low" | "medium" | "high" | "critical"
  data_domain_id: number
  affected_data_domain_id: number
  affected_subject: SubjectWrite
  suggested_assignee_id?: number | null
}
