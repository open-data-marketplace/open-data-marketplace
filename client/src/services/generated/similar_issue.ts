import type { IssueDomain } from './issue_domain'
import type { IssueSubjectSummary } from './issue_subject_summary'
import type { MatchReason } from './match_reason'

export interface SimilarIssue {
  id: number
  reference: string
  title: string
  description: string
  status: string
  category: string | null
  quality_dimension: string | null
  severity: string
  priority: string
  data_domain: IssueDomain
  primary_subject: IssueSubjectSummary | null
  similarity_score: number
  similarity_label: "Very similar" | "Similar" | "Possibly related"
  match_reasons: MatchReason[]
  resolution_summary?: string | null
  closure_outcome?: string | null
  resolved_at?: string | null
  created_at: string
  updated_at: string
}
