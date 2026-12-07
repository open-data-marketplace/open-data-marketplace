import type { SourceTypeOption } from './generated/source_type_option'
import { request } from './auth'
import type { AssetAttributes } from './generated/asset_attributes'
import type { AssetAttributeTypePage } from './generated/asset_attribute_type_page'
import type { AssetAttributeTypeRead } from './generated/asset_attribute_type_read'
import type { AssetAttributeValuesUpdate } from './generated/asset_attribute_values_update'
import type { AssetBusinessMetadataRead } from './generated/asset_business_metadata_read'
import type { AssetBusinessMetadataUpdate } from './generated/asset_business_metadata_update'
import type { AssetEditRead } from './generated/asset_edit_read'
import type { JsonValue } from './generated/json_value'
import type { AssetCreate } from './generated/asset_create'
import type { AssetDetailRead } from './generated/asset_detail_read'
import type { AssetPage } from './generated/asset_page'
import type { AssetRead } from './generated/asset_read'
import type { AssetRelationshipGroups } from './generated/asset_relationship_groups'
import type { AssetRelationshipPage } from './generated/asset_relationship_page'
import type { AssetRelationshipRead } from './generated/asset_relationship_read'
import type { AssetRelationshipTypeConstraintInput } from './generated/asset_relationship_type_constraint_input'
import type { AssetRelationshipTypeCreate } from './generated/asset_relationship_type_create'
import type { AssetRelationshipTypePage } from './generated/asset_relationship_type_page'
import type { AssetRelationshipTypeRead } from './generated/asset_relationship_type_read'
import type { AssetRelationshipTypeUpdate } from './generated/asset_relationship_type_update'
import type { AssetSummary } from './generated/asset_summary'
import type { AssetTypeCreate } from './generated/asset_type_create'
import type { AssetTypePage } from './generated/asset_type_page'
import type { AssetTypeRead } from './generated/asset_type_read'
import type { AssetTypeUpdate } from './generated/asset_type_update'
import type { AssetUpdate } from './generated/asset_update'
import type { LineageGraphResponse } from './generated/lineage_graph_response'

export type Asset = AssetRead
export type AssetType = AssetTypeRead
export type AssetStatus = AssetRead['status']
export type AssetOrigin = AssetRead['origin']
export type AssetDetail = AssetDetailRead
export type AssetEdit = AssetEditRead
export type AssetRelationship = AssetRelationshipRead
export type AssetRelationshipType = AssetRelationshipTypeRead
export type AssetRelationshipTypeConstraint = AssetRelationshipTypeConstraintInput
export type AssetAttributeType = AssetAttributeTypeRead
export type {
  AssetBusinessMetadataRead,
  AssetBusinessMetadataUpdate,
  AssetAttributes,
  AssetAttributeTypePage,
  AssetAttributeValuesUpdate,
  JsonValue,
}
export type AssetRelationshipDirection = 'incoming' | 'outgoing' | 'both'
export type {
  AssetRelationshipGroups,
  AssetRelationshipPage,
  AssetRelationshipTypeCreate,
  AssetRelationshipTypeConstraintInput,
  AssetRelationshipTypePage,
  AssetRelationshipTypeUpdate,
  AssetSummary,
}
export type { AssetCreate, AssetPage, AssetTypeCreate, AssetTypePage, AssetTypeUpdate, AssetUpdate }

export interface AssetListOptions {
  search?: string
  assetTypeIds?: number[]
  statuses?: AssetStatus[]
  origins?: AssetOrigin[]
  sourceSystemIds?: number[]
  sourceTypes?: string[]
  offset?: number
  limit?: number
}

export const assetStatusLabels: Record<AssetStatus, string> = {
  active: 'Active',
  deprecated: 'Deprecated',
  archived: 'Archived',
  missing: 'Missing from source',
}

export const assetOriginLabels: Record<AssetOrigin, string> = {
  manual: 'Manual',
  discovered: 'Discovered',
}

export function listAssetTypes(includeInactive = false): Promise<AssetTypePage> {
  const params = new URLSearchParams({ include_inactive: String(includeInactive) })
  return request<AssetTypePage>(`/asset-types?${params}`, 'GET')
}

export const createAssetType = (data: AssetTypeCreate) =>
  request<AssetTypeRead>('/asset-types', 'POST', data)
export const updateAssetType = (id: number, data: AssetTypeUpdate) =>
  request<AssetTypeRead>(`/asset-types/${id}`, 'PATCH', data)
export const deactivateAssetType = (id: number) =>
  request<AssetTypeRead>(`/asset-types/${id}`, 'DELETE')

// Filter choices follow the installed adapters rather than a second hard-coded technology list.
export const listAssetSourceTypes = () => request<SourceTypeOption[]>('/assets/source-types', 'GET')

export function listAssets(
  options: AssetListOptions & { dataDomainIds?: number[]; includeUnassignedDomains?: boolean } = {},
  signal?: AbortSignal,
): Promise<AssetPage> {
  const params = new URLSearchParams()
  if (options.search) params.set('search', options.search)
  for (const id of options.dataDomainIds ?? []) params.append('data_domain_ids', String(id))
  if (options.includeUnassignedDomains) params.set('include_unassigned_domains', 'true')
  if (options.offset !== undefined) params.set('offset', String(options.offset))
  if (options.limit !== undefined) params.set('limit', String(options.limit))
  for (const id of options.assetTypeIds ?? []) params.append('asset_type_ids', String(id))
  for (const status of options.statuses ?? []) params.append('statuses', status)
  for (const origin of options.origins ?? []) params.append('origins', origin)
  for (const id of options.sourceSystemIds ?? []) params.append('source_system_ids', String(id))
  for (const code of options.sourceTypes ?? []) params.append('source_types', code)
  return request<AssetPage>(`/assets?${params}`, 'GET', undefined, undefined, signal)
}

export const getAsset = (id: number, includeRelationships = false) =>
  request<AssetDetailRead>(`/assets/${id}?include_relationships=${includeRelationships}`, 'GET')
export function getAssetLineage(
  id: number,
  options: {
    direction?: 'upstream' | 'downstream' | 'both'
    depth?: number
    level?: 'table' | 'column'
    provider?: 'persisted' | 'databricks'
  } = {},
  signal?: AbortSignal,
): Promise<LineageGraphResponse> {
  const params = new URLSearchParams({
    direction: options.direction ?? 'both',
    depth: String(options.depth ?? 3),
    level: options.level ?? 'table',
    provider: options.provider ?? 'persisted',
  })
  return request<LineageGraphResponse>(
    `/assets/${id}/lineage?${params}`,
    'GET',
    undefined,
    undefined,
    signal,
  )
}
export const createAsset = (data: AssetCreate) => request<AssetRead>('/assets', 'POST', data)
export const updateAsset = (id: number, data: AssetUpdate) =>
  request<AssetRead>(`/assets/${id}`, 'PATCH', data)
export const getAssetForEdit = (id: number) =>
  request<AssetEditRead>(`/data-assets/${id}/edit`, 'GET')
export const updateAssetBusinessMetadata = (id: number, data: AssetBusinessMetadataUpdate) =>
  request<AssetBusinessMetadataRead>(`/data-assets/${id}`, 'PATCH', data)
export const archiveAsset = (id: number) => request<AssetRead>(`/assets/${id}`, 'DELETE')

export interface AssetRelatedListOptions {
  relationshipTypeIds?: number[]
  offset?: number
  limit?: number
}

function relatedParams(options: AssetRelatedListOptions, params = new URLSearchParams()) {
  if (options.offset !== undefined) params.set('offset', String(options.offset))
  if (options.limit !== undefined) params.set('limit', String(options.limit))
  for (const id of options.relationshipTypeIds ?? [])
    params.append('relationship_type_ids', String(id))
  return params
}

export function listAssetRelationships(
  assetId: number,
  options: AssetRelatedListOptions & {
    direction?: AssetRelationshipDirection
    relationshipTypeCode?: string
    targetAssetTypeCodes?: string[]
  } = {},
): Promise<AssetRelationshipPage> {
  const params = relatedParams(
    options,
    new URLSearchParams({ direction: options.direction ?? 'both' }),
  )
  if (options.relationshipTypeCode)
    params.set('relationship_type_code', options.relationshipTypeCode)
  for (const code of options.targetAssetTypeCodes ?? [])
    params.append('target_asset_type_codes', code)
  return request<AssetRelationshipPage>(`/assets/${assetId}/relationships?${params}`, 'GET')
}

export const listChildAssets = (assetId: number, options: AssetRelatedListOptions = {}) =>
  request<AssetPage>(`/assets/${assetId}/children?${relatedParams(options)}`, 'GET')

export const deleteAssetRelationship = (id: number) =>
  request<void>(`/asset-relationships/${id}`, 'DELETE')

export function listAssetRelationshipTypes(
  includeInactive = false,
): Promise<AssetRelationshipTypePage> {
  const params = new URLSearchParams({ include_inactive: String(includeInactive) })
  return request<AssetRelationshipTypePage>(`/asset-relationship-types?${params}`, 'GET')
}
export const createAssetRelationshipType = (data: AssetRelationshipTypeCreate) =>
  request<AssetRelationshipTypeRead>('/asset-relationship-types', 'POST', data)
export const updateAssetRelationshipType = (id: number, data: AssetRelationshipTypeUpdate) =>
  request<AssetRelationshipTypeRead>(`/asset-relationship-types/${id}`, 'PATCH', data)
export const deactivateAssetRelationshipType = (id: number) =>
  request<AssetRelationshipTypeRead>(`/asset-relationship-types/${id}`, 'DELETE')

export function listAssetAttributeTypes(
  assetTypeId: number,
  includeInactive = false,
): Promise<AssetAttributeTypePage> {
  const params = new URLSearchParams({ include_inactive: String(includeInactive) })
  return request<AssetAttributeTypePage>(
    `/asset-types/${assetTypeId}/attribute-types?${params}`,
    'GET',
  )
}
// A null value removes that attribute's value.
export const updateAssetAttributes = (
  assetId: number,
  values: AssetAttributeValuesUpdate['values'],
) => request<AssetAttributes>(`/assets/${assetId}/attributes`, 'PATCH', { values })
export const setAssetAttribute = (assetId: number, code: string, value: JsonValue) =>
  request<AssetAttributes>(`/assets/${assetId}/attributes/${encodeURIComponent(code)}`, 'PUT', {
    value,
  })
export const removeAssetAttribute = (assetId: number, code: string) =>
  request<AssetAttributes>(`/assets/${assetId}/attributes/${encodeURIComponent(code)}`, 'DELETE')

// Document fields reuse the generated Asset page contract and ordinary catalogue-read authorization.
export const listDocumentFields = (assetId: number, offset = 0, limit = 100) =>
  request<AssetPage>(`/assets/${assetId}/document-fields?offset=${offset}&limit=${limit}`, 'GET')
