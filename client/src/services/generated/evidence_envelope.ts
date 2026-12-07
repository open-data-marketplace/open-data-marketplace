export interface EvidenceEnvelope {
  evidence_id: string
  source_capability: string
  observed_at: string
  expires_at: string
  payload: Record<string, unknown>
  summary: string
}
