import type { SubjectWrite } from './subject_write'

export interface IssueCreate {
  title: string
  description: string
  expected_state?: string | null
  business_impact?: string | null
  category?: "QUALITY" | "COVERAGE" | "SEMANTICS" | "GOVERNANCE" | "PRODUCT_CONTRACT" | "ACCESS" | null
  severity?: "low" | "medium" | "high" | "critical"
  priority?: "low" | "medium" | "high" | "critical"
  suggested_assignee_id?: number | null
  evidence_url?: string | null
  data_domain_id: number
  acceptance_criteria?: string | null
  target_at?: string | null
  subjects?: SubjectWrite[]
}
