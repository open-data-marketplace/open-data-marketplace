export interface EvidenceRead {
  id: number
  issue_id: number
  action_id: number | null
  evidence_type: string
  explanation: string
  submitted_by: number | null
  external_url: string | null
  business_term_revision_id: number | null
  result_id: number | null
  created_at: string
  attachment_filename?: string | null
  attachment_media_type?: string | null
  attachment_size_bytes?: number | null
}
