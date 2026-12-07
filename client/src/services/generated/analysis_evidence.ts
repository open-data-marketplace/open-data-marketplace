import type { JsonValue } from './json_value'

export interface AnalysisEvidence {
  kind: string
  evidence_id?: number | null
  summary: string
  qualifies?: boolean | null
  reason_code?: string | null
  details: Record<string, JsonValue>
}
