import type { ResolvedFilters } from './resolved_filters'
import type { EvaluationMetadata } from './evaluation_metadata'
import type { KPIDefinition } from './kpidefinition'
import type { OverlapRequest } from './overlap_request'
import type { Metric } from './metric'
import type { GapRecord } from './gap_record'
import type { ResultPagination } from './result_pagination'

export interface OverlapResponse {
  applied_scope: ResolvedFilters
  evaluation: EvaluationMetadata
  definitions: KPIDefinition[]
  limitations: string[]
  request: OverlapRequest
  eligible_total: number
  matching_total: number
  percentage: number | null
  percentage_status: "available" | "not_applicable"
  indicators: Metric[]
  records: GapRecord[]
  pagination: ResultPagination
}
