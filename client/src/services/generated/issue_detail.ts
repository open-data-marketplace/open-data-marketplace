import type { RefSummary } from './ref_summary'
import type { SubjectRead } from './subject_read'

export interface IssueDetail {
  id: number
  reference: string
  title: string
  category: string | null
  status: string
  closure_outcome: string | null
  severity: string
  priority: string
  owner: RefSummary | null
  data_domain: RefSummary
  primary_subject: SubjectRead | null
  target_at: string | null
  created_at: string
  updated_at: string
  blocked: boolean
  overdue: boolean
  version: number
  allowed_actions: string[]
  description: string
  expected_state: string | null
  business_impact: string | null
  reporter: RefSummary | null
  suggested_assignee_id: number | null
  origin: string
  quality_last_seen_at?: string | null
  recurred_from_issue?: RefSummary | null
  root_cause: string | null
  acceptance_criteria: string | null
  resolution_summary: string | null
  blocked_reason: string | null
  verified_at: string | null
  closed_at: string | null
  resolved_at?: string | null
  resolved_by?: RefSummary | null
  duplicate_of_id: number | null
  risk_acceptance_rationale: string | null
  risk_review_at: string | null
  subjects: SubjectRead[]
  observed_outcome?: string | null
  quality_dimension?: string | null
  non_quality_issue_type?: string | null
  related_issue_id?: number | null
  remediation_approach?: string | null
  responsible_team_name?: string | null
  has_dependencies?: boolean | null
  dependency_description?: string | null
  planning_notes?: string | null
  verification_result?: "PASSED" | "FAILED" | null
  verification_method?: "DATA_QUALITY_CHECK" | "DATA_COMPARISON" | "MANUAL_VALIDATION" | "BUSINESS_VALIDATION" | "TECHNICAL_VALIDATION" | "OTHER" | null
  verification_notes?: string | null
  verification_comments?: string | null
}
