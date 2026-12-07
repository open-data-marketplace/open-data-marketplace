import { ApiError, apiFetch, request } from './auth'
import type { LogicalDataModelBrowsePage } from './generated/logical_data_model_browse_page'
import type { LogicalEntityBrowsePage } from './generated/logical_entity_browse_page'
import type { LogicalAttributeBrowsePage } from './generated/logical_attribute_browse_page'
import type { LogicalDataModelDiagram } from './generated/logical_data_model_diagram'
import type { LogicalIdentifierFilter } from './generated/logical_identifier_filter'
import type { LogicalModelAttributeBrowsePage } from './generated/logical_model_attribute_browse_page'

export interface LogicalModelAttributeListOptions {
  search?: string
  entityId?: number
  identifier?: LogicalIdentifierFilter
  offset?: number
  limit?: number
}

export function listLogicalModelAttributes(
  modelId: number,
  options: LogicalModelAttributeListOptions = {},
  signal?: AbortSignal,
): Promise<LogicalModelAttributeBrowsePage> {
  const params = new URLSearchParams()
  if (options.search) params.set('search', options.search)
  if (options.entityId !== undefined) params.set('entity_id', String(options.entityId))
  if (options.identifier) params.set('identifier', options.identifier)
  if (options.offset !== undefined) params.set('offset', String(options.offset))
  if (options.limit !== undefined) params.set('limit', String(options.limit))
  return request<LogicalModelAttributeBrowsePage>(
    `/logical-data-models/${modelId}/attributes?${params}`,
    'GET',
    undefined,
    undefined,
    signal,
  )
}

export interface LogicalDataModelListOptions {
  search?: string
  domain?: string
  domains?: string[]
  status?: 'published'
  offset?: number
  limit?: number
}

export const deleteLogicalDataModel = (id: number) =>
  request<void>(`/logical-data-models/${id}`, 'DELETE')

export interface LogicalEntityListOptions {
  search?: string
  sortBy?: 'ordinal' | 'name'
  sortDirection?: 'asc' | 'desc'
  offset?: number
  limit?: number
}

export function listLogicalDataModels(
  options: LogicalDataModelListOptions = {},
  signal?: AbortSignal,
): Promise<LogicalDataModelBrowsePage> {
  const params = new URLSearchParams()
  if (options.search) params.set('search', options.search)
  if (options.domain) params.set('domain', options.domain)
  // Unassigned and each exact Domain remain independent catalogue choices.
  for (const domain of options.domains ?? []) params.append('domains', domain)
  if (options.status) params.set('status', options.status)
  if (options.offset !== undefined) params.set('offset', String(options.offset))
  if (options.limit !== undefined) params.set('limit', String(options.limit))
  return request<LogicalDataModelBrowsePage>(
    `/logical-data-models?${params}`,
    'GET',
    undefined,
    undefined,
    signal,
  )
}

export function listLogicalEntities(
  modelId: number,
  options: LogicalEntityListOptions = {},
  signal?: AbortSignal,
): Promise<LogicalEntityBrowsePage> {
  const params = new URLSearchParams()
  if (options.search) params.set('search', options.search)
  if (options.sortBy) params.set('sort_by', options.sortBy)
  if (options.sortDirection) params.set('sort_direction', options.sortDirection)
  if (options.offset !== undefined) params.set('offset', String(options.offset))
  if (options.limit !== undefined) params.set('limit', String(options.limit))
  return request<LogicalEntityBrowsePage>(
    `/logical-data-models/${modelId}/entities?${params}`,
    'GET',
    undefined,
    undefined,
    signal,
  )
}

export function getLogicalDataModelDiagram(
  modelId: number,
  includeExternal = false,
  signal?: AbortSignal,
): Promise<LogicalDataModelDiagram> {
  return request<LogicalDataModelDiagram>(
    `/logical-data-models/${modelId}/diagram?include_external=${includeExternal}`,
    'GET',
    undefined,
    undefined,
    signal,
  )
}

export function listLogicalAttributes(
  entityId: number,
  options: LogicalEntityListOptions = {},
  signal?: AbortSignal,
): Promise<LogicalAttributeBrowsePage> {
  const params = new URLSearchParams()
  if (options.search) params.set('search', options.search)
  if (options.sortBy) params.set('sort_by', options.sortBy)
  if (options.sortDirection) params.set('sort_direction', options.sortDirection)
  if (options.offset !== undefined) params.set('offset', String(options.offset))
  if (options.limit !== undefined) params.set('limit', String(options.limit))
  return request<LogicalAttributeBrowsePage>(
    `/logical-entities/${entityId}/attributes?${params}`,
    'GET',
    undefined,
    undefined,
    signal,
  )
}

export async function downloadLogicalModelDbml(
  modelId: number,
  includeExternal: boolean,
  signal: AbortSignal,
): Promise<void> {
  // Session authentication and expiry handling stay identical to other metadata downloads.
  const response = await apiFetch(
    `/logical-data-models/${modelId}/exports/dbml?include_external=${includeExternal}`,
    { method: 'GET', signal },
  )
  if (!response.ok) {
    const payload: unknown = await response.json().catch(() => null)
    const detail =
      payload && typeof payload === 'object' && 'detail' in payload ? payload.detail : null
    const message =
      typeof detail === 'string'
        ? detail
        : detail &&
            typeof detail === 'object' &&
            'message' in detail &&
            typeof detail.message === 'string'
          ? detail.message
          : 'DBML export failed. Please try again.'
    throw new ApiError(message, response.status)
  }
  if (!response.headers.get('Content-Type')?.toLowerCase().startsWith('text/plain')) {
    throw new ApiError('The export response was not a DBML file. Please try again.', 502)
  }
  const disposition = response.headers.get('Content-Disposition') ?? ''
  let filename = disposition.match(/filename="([^"]+)"/i)?.[1] ?? `logical-model-${modelId}.dbml`
  const encoded = disposition.match(/filename\*=UTF-8''([^;]+)/i)?.[1]
  if (encoded) {
    try {
      filename = decodeURIComponent(encoded)
    } catch {
      throw new ApiError('The export filename could not be read. Please try again.', 502)
    }
  }
  filename = filename.replace(/[/\\\p{Cc}]/gu, '-')
  if (!filename.toLowerCase().endsWith('.dbml')) {
    throw new ApiError('The export filename is invalid. Please try again.', 502)
  }
  const blob = await response.blob()
  // A response completing after navigation must never download the previous model.
  signal.throwIfAborted()
  const url = URL.createObjectURL(blob)
  const anchor = document.createElement('a')
  try {
    anchor.href = url
    anchor.download = filename
    document.body.append(anchor)
    anchor.click()
  } finally {
    anchor.remove()
    // Let the browser consume the URL before releasing it, as with existing Excel downloads.
    setTimeout(() => URL.revokeObjectURL(url), 1000)
  }
}

// Details use generated API contracts and retain independent mapping pagination.
export function getLogicalConceptDetail(
  modelId: number,
  kind: 'entities' | 'attributes',
  id: number,
  businessOffset = 0,
  physicalOffset = 0,
  signal?: AbortSignal,
): Promise<
  | import('./generated/logical_entity_detail').LogicalEntityDetail
  | import('./generated/logical_attribute_detail').LogicalAttributeDetail
> {
  const params = new URLSearchParams({
    business_offset: String(businessOffset),
    physical_offset: String(physicalOffset),
  })
  return request(
    `/logical-data-models/${modelId}/${kind}/${id}?${params}`,
    'GET',
    undefined,
    undefined,
    signal,
  )
}

export function getLogicalLinkEditor(
  modelId: number,
  kind: 'entities' | 'attributes',
  id: number,
  signal?: AbortSignal,
): Promise<import('./generated/logical_link_editor').LogicalLinkEditor> {
  // Current selections are authorized independently from read-only catalogue details.
  return request(
    `/logical-data-models/${modelId}/${kind}/${id}/links`,
    'GET',
    undefined,
    undefined,
    signal,
  )
}
export function searchLogicalLinkOptions(
  modelId: number,
  kind: 'entities' | 'attributes',
  id: number,
  layer: 'business' | 'physical' | 'database' | 'schema' | 'collection',
  search: string,
  signal?: AbortSignal,
  scope: {
    collectionId?: number | null
    databaseId?: number | null
    schemaId?: number | null
  } = {},
): Promise<import('./generated/logical_link_option').LogicalLinkOption[]> {
  // The server filters semantic level and private visibility before returning a bounded search.
  const query = new URLSearchParams({ layer, search })
  if (scope.databaseId != null) query.set('database_id', String(scope.databaseId))
  if (scope.collectionId != null) query.set('collection_id', String(scope.collectionId))
  if (scope.schemaId != null) query.set('schema_id', String(scope.schemaId))
  return request(
    `/logical-data-models/${modelId}/${kind}/${id}/links/options?${query}`,
    'GET',
    undefined,
    undefined,
    signal,
  )
}
export function updateLogicalLinks(
  modelId: number,
  kind: 'entities' | 'attributes',
  id: number,
  payload: import('./generated/logical_links_update').LogicalLinksUpdate,
): Promise<import('./generated/logical_link_editor').LogicalLinkEditor> {
  // Only two nullable selections and the reviewed row version are sent to the mutation endpoint.
  return request(`/logical-data-models/${modelId}/${kind}/${id}/links`, 'PUT', payload)
}
