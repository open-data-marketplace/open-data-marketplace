export interface IssueSourceProvenance {
  evidence_id: string
  source_capability?: "data_issue"
  observed_at: string
  expires_at: string
  resource_version: number
  updated_at: string
}
