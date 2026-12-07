import type { ResolvedFilters } from './resolved_filters'
import type { EvaluationMetadata } from './evaluation_metadata'
import type { KPIDefinition } from './kpidefinition'
import type { SourcesRequest } from './sources_request'
import type { GapCounts } from './gap_counts'
import type { SourceRow } from './source_row'
import type { ResultPagination } from './result_pagination'

export interface SourcesResponse {
  applied_scope: ResolvedFilters
  evaluation: EvaluationMetadata
  definitions: KPIDefinition[]
  limitations: string[]
  request: SourcesRequest
  totals: GapCounts
  source_total: number
  rows: SourceRow[]
  pagination: ResultPagination
}
