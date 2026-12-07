import type { OverlapResponse } from './overlap_response'

export interface OverlapBlock {
  kind?: "overlap"
  data: OverlapResponse
}
