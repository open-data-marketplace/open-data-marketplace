import type { SourcesResponse } from './sources_response'

export interface SourcesBlock {
  kind?: "sources"
  data: SourcesResponse
}
