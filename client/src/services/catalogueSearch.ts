import { ApiError, apiFetch, request } from './auth'
import type { SearchEntityType, SearchResponse, SearchResultItem } from './search'
export type { SearchEntityType } from './search'

// Faceted catalogue queries load with Search, keeping Discover's initial search field small.
export interface SearchOptions {
  query: string
  tagId?: number
  entityType?: SearchEntityType
  contentTypes?: SearchEntityType[]
  domainIds?: number[]
  applicationDomainIds?: number[]
  sourceSystemIds?: number[]
  statuses?: string[]
  ownerIds?: number[]
  offset?: number
  limit?: number
  signal?: AbortSignal
}

type SearchPage = Pick<SearchResponse, 'query' | 'results'>
type SearchSummary = Pick<SearchResponse, 'counts' | 'total' | 'facets'>
const SEARCH_STREAM = 'application/x-ndjson'

export function searchMarketplace(
  options: SearchOptions,
  onPage?: (page: SearchPage) => void,
): Promise<SearchResponse> {
  // Tag results keep the existing search response contract and permanent server-side scope.
  const params = new URLSearchParams(options.tagId ? {} : { q: options.query })
  if (options.entityType) params.set('entity_type', options.entityType)
  for (const type of options.contentTypes ?? []) params.append('content_types', type)
  for (const id of options.domainIds ?? []) params.append('domain_ids', String(id))
  for (const id of options.applicationDomainIds ?? [])
    params.append('application_domain_ids', String(id))
  for (const id of options.sourceSystemIds ?? []) params.append('source_system_ids', String(id))
  for (const status of options.statuses ?? []) params.append('statuses', status)
  for (const id of options.ownerIds ?? []) params.append('owner_ids', String(id))
  if (options.offset !== undefined) params.set('offset', String(options.offset))
  if (options.limit !== undefined) params.set('limit', String(options.limit))
  const path = `${options.tagId ? `/tags/${options.tagId}/results` : '/search'}?${params}`
  if (onPage && !options.tagId && options.entityType === 'data_asset') {
    return streamAssetSearch(path, onPage, options.signal)
  }
  return request<SearchResponse>(path, 'GET', undefined, undefined, options.signal)
}

async function streamAssetSearch(
  path: string,
  onPage: (page: SearchPage) => void,
  signal: AbortSignal | undefined,
): Promise<SearchResponse> {
  // Rows and their exact refinements share one authenticated, rate-limited Search request.
  const response = await apiFetch(path, {
    method: 'GET',
    headers: { Accept: SEARCH_STREAM },
    signal,
  })
  if (!response.ok) {
    const body: { detail?: unknown } | null = await response.json().catch(() => null)
    const message =
      typeof body?.detail === 'string' ? body.detail : 'Search results could not be loaded.'
    throw new ApiError(message, response.status)
  }
  // A compatible server that sends regular JSON still provides complete results.
  if (!response.headers.get('content-type')?.includes(SEARCH_STREAM)) return response.json()
  if (!response.body) throw new Error('Search results connection was interrupted.')

  const reader = response.body.pipeThrough(new TextDecoderStream()).getReader()
  let pending = ''
  let page: SearchPage | undefined
  let result: SearchResponse | undefined
  try {
    // A proxy may deliver the two records together or split either across chunks.
    while (true) {
      const { value, done } = await reader.read()
      if (done) {
        // Let the server finish the response normally after the summary record.
        if (result) return result
        throw new Error('Search counts and filters could not be loaded.')
      }
      pending += value
      let boundary = pending.indexOf('\n')
      while (boundary >= 0) {
        const frame = JSON.parse(pending.slice(0, boundary)) as
          SearchPage | SearchSummary | { detail: string }
        pending = pending.slice(boundary + 1)
        if ('detail' in frame) throw new Error(frame.detail)
        if ('results' in frame) {
          page = frame
          onPage(page)
        } else if (page) {
          result = { ...page, ...frame }
        }
        boundary = pending.indexOf('\n')
      }
    }
  } finally {
    // Aborting or navigating away stops the reader for the superseded Search.
    await reader.cancel().catch(() => undefined)
    reader.releaseLock()
  }
}

export function searchScopedSuggestions(
  query: string,
  entityType: SearchEntityType | undefined,
  signal: AbortSignal | undefined,
  filters: Pick<SearchOptions, 'domainIds' | 'applicationDomainIds'>,
): Promise<SearchResultItem[]> {
  // Scope governance and application context independently before the server chooses suggestions.
  const params = new URLSearchParams({ q: query, limit: '4' })
  if (entityType) params.set('entity_type', entityType)
  for (const id of filters.domainIds ?? []) params.append('domain_ids', String(id))
  for (const id of filters.applicationDomainIds ?? [])
    params.append('application_domain_ids', String(id))
  return request(`/search/suggestions?${params}`, 'GET', undefined, undefined, signal)
}
