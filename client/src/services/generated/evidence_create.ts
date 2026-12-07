export interface EvidenceCreate {
  expected_version: number
  evidence_type: "INVESTIGATION" | "REMEDIATION" | "VERIFICATION" | "LINK"
  explanation: string
  action_id?: number | null
  external_url?: string | null
  business_term_revision_id?: number | null
  result_id?: number | null
}
