import type { SimilarIssue } from './similar_issue'

export interface SimilarIssuePage {
  mode: "existing_issue" | "description"
  query_summary: string
  returned_count: number
  items: SimilarIssue[]
  summary: string
  truncated?: boolean
  warnings?: string[]
}
