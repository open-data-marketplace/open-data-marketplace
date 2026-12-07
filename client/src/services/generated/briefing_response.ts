import type { ResolvedFilters } from './resolved_filters'
import type { EvaluationMetadata } from './evaluation_metadata'
import type { KPIDefinition } from './kpidefinition'
import type { BriefingRequest } from './briefing_request'
import type { Overview } from './overview'
import type { OverlapResponse } from './overlap_response'
import type { SourcesResponse } from './sources_response'
import type { ContractDiagnosticsResponse } from './contract_diagnostics_response'
import type { ResponsibilitiesResponse } from './responsibilities_response'
import type { GapRecord } from './gap_record'

export interface BriefingResponse {
  applied_scope: ResolvedFilters
  evaluation: EvaluationMetadata
  definitions: KPIDefinition[]
  limitations: string[]
  request: BriefingRequest
  domain_id: number
  domain_name: string
  overview: Overview
  overlaps: OverlapResponse[]
  sources: SourcesResponse | null
  contract_diagnostics: ContractDiagnosticsResponse | null
  responsibilities: ResponsibilitiesResponse | null
  representative_findings: GapRecord[]
  example_selection: string
  suggested_discussion_questions: string[]
  section_availability: Record<string, "available" | "not_selected" | "unavailable">
  section_errors?: Record<string, string>
}
