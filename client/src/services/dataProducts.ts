import { request } from './auth'
import type { DataProductDefinitionSuggestionRequest } from './generated/data_product_definition_suggestion_request'
import type { DataProductDefinitionSuggestionResponse } from './generated/data_product_definition_suggestion_response'
import type { DataProduct } from './generated/data_product'
import type { DataProductDetail } from './generated/data_product_detail'
import type { DataProductCreate } from './generated/data_product_create'
import type { DataProductUpdate } from './generated/data_product_update'
import type { DataProductDiscoveryPage } from './generated/data_product_discovery_page'
export type { DataProductDiscoveryPage } from './generated/data_product_discovery_page'
export type { DataProductDiscoveryItem } from './generated/data_product_discovery_item'

export interface DataProductQuery {
  search?: string
  nameDefinitionOnly?: boolean
  sort?: 'name-asc' | 'name-desc' | 'updated' | 'quality-high' | 'quality-low'
  offset?: number
  limit?: number
  domainIds?: string[]
  dataFormat?: DataProduct['data_format']
  forConsumption?: boolean
  statuses?: string[]
  types?: string[]
  certifications?: string[]
  qualityStatuses?: string[]
  publicationMethods?: string[]
  classifications?: string[]
  versionScope?: 'all' | 'latest_published'
  grouped?: boolean
  mine?: boolean
  signal?: AbortSignal
}

export function queryDataProducts(
  options: DataProductQuery = {},
): Promise<DataProductDiscoveryPage> {
  // Ask for a bounded page; counts and display metadata are computed by the catalogue API.
  const params = new URLSearchParams({
    search: options.search ?? '',
    sort: options.sort ?? 'name-asc',
    offset: String(options.offset ?? 0),
    limit: String(options.limit ?? 20),
  })
  if (options.nameDefinitionOnly && options.search?.trim())
    params.set('name_definition_only', 'true')
  if (options.forConsumption) params.set('for_consumption', 'true')
  if (options.dataFormat) params.set('data_format', options.dataFormat)
  for (const id of options.domainIds ?? []) params.append('domain_ids', id)
  for (const value of options.statuses ?? []) params.append('statuses', value)
  for (const value of options.types ?? []) params.append('types', value)
  for (const value of options.certifications ?? []) params.append('certifications', value)
  for (const value of options.qualityStatuses ?? []) params.append('quality_statuses', value)
  for (const value of options.publicationMethods ?? []) params.append('publication_methods', value)
  for (const value of options.classifications ?? []) params.append('classifications', value)
  if (options.versionScope) params.set('version_scope', options.versionScope)
  if (options.grouped) params.set('grouped', 'true')
  if (options.mine) params.set('mine', 'true')
  return request(`/data-products/discovery?${params}`, 'GET', undefined, undefined, options.signal)
}

export type { DataProduct } from './generated/data_product'
// The UI always chooses a status; partial API edits preserve omitted fields.
export type DataProductWrite = DataProductCreate & { status: DataProduct['status'] }

export const createDataProduct = (data: DataProductCreate) =>
  request<DataProduct>('/data-products/ui-creations', 'POST', data)
// Public discovery uses the same read helper and does not include the signed-in review score.
export const getDataProduct = (id: number) =>
  request<DataProduct & Partial<Pick<DataProductDetail, 'review_score'>>>(
    `/data-products/${id}`,
    'GET',
  )
export const updateDataProduct = (id: number, data: DataProductUpdate, revision: string) =>
  // Preserve the precision of the server revision when sending the editor's precondition.
  request<DataProduct>(`/data-products/${id}/ui-updates`, 'PUT', data, {
    'If-Match': `"${revision}"`,
  })
export const deleteDataProduct = (id: number) => request<void>(`/data-products/${id}`, 'DELETE')

// Load the signed-in owner's requests independently of contract approvals.
export const listOwnershipTasks = (offset = 0, limit = 5, status: 'open' | 'completed' = 'open') =>
  request<import('./generated/data_product_ownership_task_page').DataProductOwnershipTaskPage>(
    `/data-products/ownership-tasks/me?offset=${offset}&limit=${limit}${
      status === 'completed' ? '&status=completed' : ''
    }`,
    'GET',
  )

export const summarizeMyOwnershipTasks = () =>
  request<
    import('./generated/data_product_ownership_task_summary').DataProductOwnershipTaskSummary
  >('/data-products/ownership-tasks/me/summary', 'GET')

// Acceptance is a deliberate owner action, recorded with the owner's motivation.
export const acknowledgeOwnership = (
  id: number,
  data: import('./generated/data_product_ownership_acknowledgement').DataProductOwnershipAcknowledgement,
) => request<DataProduct>(`/data-products/${id}/acknowledge-ownership`, 'POST', data)

export function listDataProductPredecessors(search: string, signal?: AbortSignal, offset = 0) {
  // The server filters publication authority and family eligibility before the bounded page.
  const params = new URLSearchParams({ search, offset: String(offset), limit: '20' })
  return request<import('./generated/data_product_predecessor_page').DataProductPredecessorPage>(
    `/data-products/predecessor-choices?${params}`,
    'GET',
    undefined,
    undefined,
    signal,
  )
}

// Generate a draft for the current form without creating or updating a Product.
export const suggestDataProductDefinition = (
  data: DataProductDefinitionSuggestionRequest,
  signal: AbortSignal,
) =>
  request<DataProductDefinitionSuggestionResponse>(
    '/data-products/suggest-definition',
    'POST',
    data,
    undefined,
    signal,
  )
