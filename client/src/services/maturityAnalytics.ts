import { request } from './auth'
import type { OverlapRequest } from './generated/overlap_request'
import type { OverlapResponse } from './generated/overlap_response'
import type { SourcesRequest } from './generated/sources_request'
import type { SourcesResponse } from './generated/sources_response'
import type { ContractDiagnosticsRequest } from './generated/contract_diagnostics_request'
import type { ContractDiagnosticsResponse } from './generated/contract_diagnostics_response'

// Pagination repeats the checked deterministic analytical request, never a model call.
export function getMaturityOverlap(body: OverlapRequest, signal: AbortSignal) {
  return request<OverlapResponse>(
    '/data-management-maturity/analysis/overlap',
    'POST',
    body,
    undefined,
    signal,
  )
}
export function getMaturitySources(body: SourcesRequest, signal: AbortSignal) {
  return request<SourcesResponse>(
    '/data-management-maturity/analysis/sources',
    'POST',
    body,
    undefined,
    signal,
  )
}
export function getContractDiagnostics(body: ContractDiagnosticsRequest, signal: AbortSignal) {
  return request<ContractDiagnosticsResponse>(
    '/data-management-maturity/analysis/contract-diagnostics',
    'POST',
    body,
    undefined,
    signal,
  )
}
