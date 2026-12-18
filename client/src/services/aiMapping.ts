import { request } from './auth'
import type { AssetPage } from './generated/asset_page'
import { listAssetTypes } from './assets'
import type { AnalysisRead } from './generated/analysis_read'
import type { SuggestionRead } from './generated/suggestion_read'
import type { MappingRequest } from './generated/mapping_request'
export type { AnalysisRead, SuggestionRead }

const root = (glossaryId: number) => `/glossaries/${glossaryId}/ai-mapping-analyses`

export function startMapping(glossaryId: number, data: MappingRequest): Promise<AnalysisRead> {
  // Only an explicit Analyze action queues a paid generation run.
  return request(root(glossaryId), 'POST', data)
}
export function getMapping(
  glossaryId: number,
  analysisId: number,
  signal?: AbortSignal,
): Promise<AnalysisRead> {
  // Refresh and polling read persisted decisions without regenerating suggestions.
  return request(`${root(glossaryId)}/${analysisId}`, 'GET', undefined, undefined, signal)
}
export function clearMapping(glossaryId: number, analysisId: number): Promise<void> {
  // Remove this saved review only; accepted canonical links belong to their normal catalogue lifecycle.
  return request(`${root(glossaryId)}/${analysisId}`, 'DELETE')
}
export function decideMapping(
  glossaryId: number,
  analysisId: number,
  suggestionId: number,
  decision: 'accept' | 'decline',
): Promise<SuggestionRead> {
  // Approval uses the checked canonical endpoint rather than separately creating a link.
  return request(
    `${root(glossaryId)}/${analysisId}/suggestions/${suggestionId}/${decision}`,
    'POST',
  )
}
export function searchMappingAssets(glossaryId: number, query: string, signal?: AbortSignal) {
  // Glossaries search within their own authorized asset scope.
  return searchMappingAssetPage(`${root(glossaryId)}/available-assets`, query, signal)
}
export async function searchMappingAssetPage(
  endpoint: string,
  query: string,
  signal?: AbortSignal,
) {
  // Resolve supported metamodel IDs, then search one bounded server-filtered catalogue page.
  const types = (await listAssetTypes()).items.filter((type) =>
    ['database', 'table'].includes(type.code),
  )
  if (!types.length) return []
  const byId = new Map(types.map((type) => [type.id, type]))
  // Each mapper's server endpoint enforces its own governance and scope rules.
  const params = new URLSearchParams({ search: query, limit: '20' })
  const page = await request<AssetPage>(
    `${endpoint}?${params}`,
    'GET',
    undefined,
    undefined,
    signal,
  )
  // Keep the search order even when a type is missing from the metamodel.
  return page.items.map((asset) => ({ asset, type: byId.get(asset.asset_type_id) }))
}
