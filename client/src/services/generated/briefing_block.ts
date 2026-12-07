import type { BriefingResponse } from './briefing_response'

export interface BriefingBlock {
  kind?: "briefing"
  data: BriefingResponse
}
