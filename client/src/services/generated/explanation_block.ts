import type { RecordExplanation } from './record_explanation'

export interface ExplanationBlock {
  kind?: "explanation"
  data: RecordExplanation
  evidence_id?: string | null
}
