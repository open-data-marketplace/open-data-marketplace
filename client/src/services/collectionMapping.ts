import { request } from './auth'
import type { AppSelectOption } from '../components/shared/AppSelect.vue'
import type { CollectionAnalysisRead } from './generated/collection_analysis_read'
import type { CollectionSuggestionRead } from './generated/collection_suggestion_read'
import type { CollectionMappingRequest } from './generated/collection_mapping_request'
import type { BusinessLogicalOption } from './generated/business_logical_option'

export type { CollectionAnalysisRead, CollectionSuggestionRead }
const root = (id: number) => `/collections/${id}/ai-mapping-analyses`

export function startCollectionMapping(id: number, data: CollectionMappingRequest) {
  return request<CollectionAnalysisRead>(root(id), 'POST', data)
}
export function getCollectionMapping(id: number, analysisId: number, signal?: AbortSignal) {
  return request<CollectionAnalysisRead>(
    `${root(id)}/${analysisId}`,
    'GET',
    undefined,
    undefined,
    signal,
  )
}
export function clearCollectionMapping(id: number, analysisId: number) {
  return request<void>(`${root(id)}/${analysisId}`, 'DELETE')
}
export function decideCollectionMapping(
  id: number,
  analysisId: number,
  suggestionId: number,
  decision: 'accept' | 'decline',
) {
  return request<CollectionSuggestionRead>(
    `${root(id)}/${analysisId}/suggestions/${suggestionId}/${decision}`,
    'POST',
  )
}
export async function searchMappingModels(
  id: number,
  search: string,
  signal?: AbortSignal,
): Promise<AppSelectOption<number | null>[]> {
  const rows = await request<BusinessLogicalOption[]>(
    `${root(id)}/available-models?${new URLSearchParams({ search })}`,
    'GET',
    undefined,
    undefined,
    signal,
  )
  return rows.map((row) => ({
    value: row.id,
    label: row.name,
    description: row.context ?? '',
    badge: 'Logical data model',
  }))
}
