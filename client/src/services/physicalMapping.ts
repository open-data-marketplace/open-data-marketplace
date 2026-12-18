import { request } from './auth'
import { searchMappingAssetPage } from './aiMapping'
import type { PhysicalAnalysisRead } from './generated/physical_analysis_read'
import type { PhysicalSuggestionRead } from './generated/physical_suggestion_read'
import type { PhysicalMappingRequest } from './generated/physical_mapping_request'
import type { PhysicalMappingAccess } from './generated/physical_mapping_access'

export type { PhysicalAnalysisRead }
const root = (id: number) => `/logical-data-models/${id}/ai-mapping-analyses`

export function getPhysicalMappingAccess(id: number, signal?: AbortSignal) {
  return request<PhysicalMappingAccess>(`${root(id)}/access`, 'GET', undefined, undefined, signal)
}
export function startPhysicalMapping(id: number, data: PhysicalMappingRequest) {
  return request<PhysicalAnalysisRead>(root(id), 'POST', data)
}
export function getPhysicalMapping(id: number, analysisId: number, signal?: AbortSignal) {
  return request<PhysicalAnalysisRead>(
    `${root(id)}/${analysisId}`,
    'GET',
    undefined,
    undefined,
    signal,
  )
}
export function clearPhysicalMapping(id: number, analysisId: number) {
  return request<void>(`${root(id)}/${analysisId}`, 'DELETE')
}
export function decidePhysicalMapping(
  id: number,
  analysisId: number,
  suggestionId: number,
  decision: 'accept' | 'decline',
) {
  return request<PhysicalSuggestionRead>(
    `${root(id)}/${analysisId}/suggestions/${suggestionId}/${decision}`,
    'POST',
  )
}
export function searchPhysicalMappingAssets(id: number, query: string, signal?: AbortSignal) {
  // A logical model uses its own authorized asset scope.
  return searchMappingAssetPage(`${root(id)}/available-assets`, query, signal)
}
