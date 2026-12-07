import type { RefSummary } from './ref_summary'
import type { SubjectRead } from './subject_read'

export interface IssueListItem {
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
}
