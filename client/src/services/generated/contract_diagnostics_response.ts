import type { ResolvedFilters } from './resolved_filters'
import type { EvaluationMetadata } from './evaluation_metadata'
import type { KPIDefinition } from './kpidefinition'
import type { ContractDiagnosticsRequest } from './contract_diagnostics_request'
import type { ContractCategory } from './contract_category'
import type { ContractFinding } from './contract_finding'
import type { ResultPagination } from './result_pagination'

export interface ContractDiagnosticsResponse {
  applied_scope: ResolvedFilters
  evaluation: EvaluationMetadata
  definitions: KPIDefinition[]
  limitations: string[]
  request: ContractDiagnosticsRequest
  eligible_total: number
  uncovered_total: number
  categories_non_additive?: true
  categories: ContractCategory[]
  records: ContractFinding[]
  pagination: ResultPagination
}
