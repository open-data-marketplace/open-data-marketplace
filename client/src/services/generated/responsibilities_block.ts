import type { ResponsibilitiesResponse } from './responsibilities_response'

export interface ResponsibilitiesBlock {
  kind?: "responsibilities"
  data: ResponsibilitiesResponse
  evidence_id?: string | null
}
