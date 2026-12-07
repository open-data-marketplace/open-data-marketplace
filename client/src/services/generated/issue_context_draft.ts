export interface IssueContextDraft {
  title: string
  description: string
  expected_state?: string | null
  business_impact?: string | null
  category?: "QUALITY" | "COVERAGE" | "SEMANTICS" | "GOVERNANCE" | "PRODUCT_CONTRACT" | "ACCESS" | null
  suggested_assignee_id?: number | null
  evidence_url?: string | null
  suggested_assignee_name?: string | null
}
