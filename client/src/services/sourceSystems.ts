import type { SourceSystemHostCheck } from './generated/source_system_host_check'
import type { SourceSystemHostCheckResult } from './generated/source_system_host_check_result'
import type { SourceRelationshipCountRead } from './generated/source_relationship_count_read'
import type { SourceSystemCodeAvailability } from './generated/source_system_code_availability'
import type { ConnectorConfiguration } from './generated/connector_configuration'
import type { SourceSetupSave } from './generated/source_setup_save'
import { anonymousVisitor } from './accessState'
import { ApiError, request } from './auth'
import type { SourceSystemCreate } from './generated/source_system_create'
import type { PublicSourceScanPageResponse } from './generated/public_source_scan_page_response'
import type { PublicSourceSystemDetailRead } from './generated/public_source_system_detail_read'
import type { PublicSourceSystemPageResponse } from './generated/public_source_system_page_response'
import type { SourceSystemDetailRead } from './generated/source_system_detail_read'
import type { SourceSystemOverviewRead } from './generated/source_system_overview_read'
import type { SourceSystemFilterOptions } from './generated/source_system_filter_options'
import type { SourceSystemPage } from './generated/source_system_page'
import type { SourceSystemManagementOptions } from './generated/source_system_management_options'
import type { SourceSystemRead } from './generated/source_system_read'
import type { SourceSystemSummary } from './generated/source_system_summary'
import type { SourceSystemUpdate } from './generated/source_system_update'
import type { SourceTypeOption } from './generated/source_type_option'
import type { ConnectionTestResult } from './generated/connection_test_result'
import type { SourceSystemConnectionTest } from './generated/source_system_connection_test'
import type { SourceSystemConnectionUpdate } from './generated/source_system_connection_update'
import type { SourceSystemConnectionCreate } from './generated/source_system_connection_create'
import type { SourceSystemConnectionRead } from './generated/source_system_connection_read'
import type { SourceSystemSyncScheduleCreate } from './generated/source_system_sync_schedule_create'
import type { SourceSystemSyncScheduleRead } from './generated/source_system_sync_schedule_read'
import type { SourceSystemSyncRunRead } from './generated/source_system_sync_run_read'
import type { SourceAssetPage } from './generated/source_asset_page'
import type { SourceRelationshipPage } from './generated/source_relationship_page'
import type { SourceSystemSyncRunPageResponse } from './generated/source_system_sync_run_page_response'
import type { SourceContainerRead } from './generated/source_container_read'
import type { ExplorerSourceSystem } from './generated/explorer_source_system'
import type { ExplorerSourceSystemPage } from './generated/explorer_source_system_page'

// Signed-in catalogue reads enrich the same public graph identity with optional metadata.
export type ExplorerSource = Pick<
  ExplorerSourceSystem,
  'id' | 'name' | 'source_type' | 'is_active'
> &
  Partial<SourceSystemRead>
export const listPublicExplorerSources = (offset: number, limit: number, signal?: AbortSignal) =>
  request<ExplorerSourceSystemPage>(
    `/application-domain-explorer/sources?offset=${offset}&limit=${limit}`,
    'GET',
    undefined,
    undefined,
    signal,
  )
export const getSourceCatalogueSystem = (id: number) =>
  request<ExplorerSourceSystem | SourceSystemDetailRead>(`/source-systems/${id}`, 'GET')

// Only registered server profiles advertise configurable connectors; historical type labels remain readable separately.
export function sourceTypeChoices(configurations?: ConnectorConfiguration[]): SourceTypeOption[] {
  // Adapter-owned variants share connection/persistence behavior while offering distinct setup requirements.
  return (configurations ?? []).flatMap(({ code, name, source_type_choices }) =>
    source_type_choices?.length
      ? source_type_choices.map(({ value, label }) => ({ code: value, name: label }))
      : [{ code, name }],
  )
}
export type { ConnectorConfiguration }
export type SourceSystem = SourceSystemRead
export type {
  SourceSystemCreate,
  SourceSystemFilterOptions,
  SourceSystemPage,
  SourceSystemSummary,
  SourceSystemUpdate,
  SourceTypeOption,
}
export type { ConnectionTestResult, SourceSystemConnectionTest, SourceSystemConnectionCreate }

export type SourceSystemSortKey =
  'name' | 'source_type' | 'environment' | 'asset_count' | 'is_active' | 'updated_at'

export interface SourceSystemListOptions {
  search?: string
  sourceTypes?: string[]
  environments?: string[]
  active?: boolean
  dataDomainId?: number | null
  applicationDomainId?: number | null
  managed?: boolean
  offset?: number
  limit?: number
  sortBy?: SourceSystemSortKey
  sortDirection?: 'asc' | 'desc'
}

export function listSourceSystems(
  options: SourceSystemListOptions = {},
  signal?: AbortSignal,
): Promise<SourceSystemPage> {
  const params = new URLSearchParams()
  if (options.managed !== undefined) params.set('managed', String(options.managed))
  // Omission includes every system; explicit null selects Enterprise Shared Capabilities.
  if (options.dataDomainId !== undefined) params.set('data_domain_id', String(options.dataDomainId))
  // Application context is filtered independently from enterprise/data-domain sharing.
  if (options.applicationDomainId !== undefined)
    params.set('application_domain_id', String(options.applicationDomainId))
  if (options.search) params.set('search', options.search)
  if (options.active !== undefined) params.set('active', String(options.active))
  if (options.offset !== undefined) params.set('offset', String(options.offset))
  if (options.limit !== undefined) params.set('limit', String(options.limit))
  if (options.sortBy) params.set('sort_by', options.sortBy)
  if (options.sortDirection) params.set('sort_direction', options.sortDirection)
  for (const type of options.sourceTypes ?? []) params.append('source_types', type)
  for (const environment of options.environments ?? []) params.append('environments', environment)
  const path = `/source-systems?${params}`
  return anonymousVisitor.value
    ? request<PublicSourceSystemPageResponse>(path, 'GET', undefined, undefined, signal)
    : request<SourceSystemPage>(path, 'GET', undefined, undefined, signal)
}

export const getSourceSystemFilterOptions = () =>
  request<SourceSystemFilterOptions>('/source-systems/filter-options', 'GET')
// A catalogue response has no connection health or operator run information.
export type SourceSystemDetailView = SourceSystemDetailRead & { catalogueProjection?: true }

export async function getSourceSystem(
  id: number,
  includeRelationshipCount = true,
): Promise<SourceSystemDetailView> {
  const detail = await request<SourceSystemDetailRead | PublicSourceSystemDetailRead>(
    `/source-systems/${id}${anonymousVisitor.value ? '/catalogue-detail' : ''}${includeRelationshipCount ? '' : '?include_relationship_count=false'}`,
    'GET',
  )
  if ('connection_health' in detail) return detail
  return {
    ...detail,
    connection_configured: false,
    credentials_configured: false,
    connection_health: 'not_configured',
    catalogueProjection: true,
    last_connection_test_at: null,
    latest_sync_run: null,
    next_scheduled_sync_at: null,
  }
}
export const getSourceRelationshipCount = (id: number) =>
  request<SourceRelationshipCountRead>(`/source-systems/${id}/relationship-count`, 'GET')
export const createSourceSystem = (data: SourceSystemCreate) =>
  request<SourceSystemRead>('/source-systems', 'POST', data)
// Exact indexed checks include inactive sources; the current source may retain its own code.
export function checkSourceSystemHost(data: SourceSystemHostCheck, signal?: AbortSignal) {
  // Use the authenticated registration check without putting the hostname in the URL.
  return request<SourceSystemHostCheckResult>(
    '/source-systems/host-check',
    'POST',
    data,
    undefined,
    signal,
  )
}

export const checkSourceSystemCode = (code: string, systemId?: number, signal?: AbortSignal) => {
  const query = new URLSearchParams({ code })
  if (systemId !== undefined) query.set('system_id', String(systemId))
  return request<SourceSystemCodeAvailability>(
    `/source-systems/code-availability?${query}`,
    'GET',
    undefined,
    undefined,
    signal,
  )
}
export const updateSourceSystem = (id: number, data: SourceSystemUpdate) =>
  request<SourceSystemRead>(`/source-systems/${id}`, 'PATCH', data)
// Resuming setup atomically cancels obsolete jobs and saves validated configuration.
export const saveSourceSetup = (id: number, data: SourceSetupSave) =>
  request<SourceSystemRead>(`/source-systems/${id}/setup`, 'PUT', data)
export const deactivateSourceSystem = (id: number) =>
  request<SourceSystemRead>(`/source-systems/${id}`, 'DELETE')
// The confirmation explicitly chooses whether Assets survive Source removal.
export const deleteSourceSystem = (id: number, retainAssets = true) =>
  request<void>(`/source-systems/${id}/permanent?retain_assets=${retainAssets}`, 'DELETE')
// A selected catalog is transient evidence and never becomes part of the saved connection.
const connectionTestQuery = (catalog?: string, warehouseDiscovery?: 'optional' | 'required') => {
  const params = new URLSearchParams()
  if (catalog) params.set('catalog', catalog)
  // The native setup can discover warehouses before the operator has selected one.
  if (warehouseDiscovery) params.set('warehouse_discovery', warehouseDiscovery)
  return params.size ? `?${params}` : ''
}

export const testDraftConnection = (
  data: SourceSystemConnectionTest,
  catalog?: string,
  warehouseDiscovery?: 'optional' | 'required',
) =>
  request<ConnectionTestResult>(
    '/source-systems/connection/test' + connectionTestQuery(catalog, warehouseDiscovery),
    'POST',
    data,
  )
export const setSourceConnection = (id: number, data: SourceSystemConnectionCreate) =>
  request<SourceSystemConnectionRead>(`/source-systems/${id}/connection`, 'PUT', data)
export const setSourceSchedule = (id: number, data: SourceSystemSyncScheduleCreate) =>
  request<SourceSystemSyncScheduleRead>(`/source-systems/${id}/schedule`, 'PUT', data)
export const syncSourceSystem = (id: number) =>
  request<SourceSystemSyncRunRead>(`/source-systems/${id}/sync`, 'POST')
export const testSourceConnection = (id: number, catalog?: string) =>
  request<ConnectionTestResult>(
    `/source-systems/${id}/connection/test${connectionTestQuery(catalog)}`,
    'POST',
  )
// Reuse an encrypted stored secret when testing changed non-secret settings.
export const testSourceDraftConnection = (
  id: number,
  data: SourceSystemConnectionCreate,
  catalog?: string,
  warehouseDiscovery?: 'optional' | 'required',
) =>
  request<ConnectionTestResult>(
    `/source-systems/${id}/connection/test-draft${connectionTestQuery(catalog, warehouseDiscovery)}`,
    'POST',
    data,
  )
export const getSourceSyncRun = (id: number, runId: number, signal?: AbortSignal) =>
  request<SourceSystemSyncRunRead>(
    `/source-systems/${id}/sync-runs/${runId}`,
    'GET',
    undefined,
    undefined,
    signal,
  )
// Both history routes support the same bounded paging and outcome filter.
function scanHistoryPath(
  id: number,
  offset: number,
  limit: number,
  status?: SourceSystemSyncRunRead['status'],
) {
  return `/source-systems/${id}/sync-runs?offset=${offset}&limit=${limit}${status ? `&status=${status}` : ''}`
}

export const listSourceSyncRuns = (
  id: number,
  offset = 0,
  limit = 8,
  status?: SourceSystemSyncRunRead['status'],
) => request<SourceSystemSyncRunPageResponse>(scanHistoryPath(id, offset, limit, status), 'GET')

export const listPublicSourceSyncRuns = (
  id: number,
  offset = 0,
  limit = 8,
  status?: SourceSystemSyncRunRead['status'],
) => request<PublicSourceScanPageResponse>(scanHistoryPath(id, offset, limit, status), 'GET')

// Period totals are calculated across all imports on the server, not a visible history page.
export const getSourceSystemOverview = (id: number, days = 30) =>
  request<SourceSystemOverviewRead>(`/source-systems/${id}/overview?days=${days}`, 'GET')

async function optionalSetting<T>(path: string): Promise<T | null> {
  try {
    return await request<T>(path, 'GET')
  } catch (error) {
    if (error instanceof ApiError && error.status === 404) return null
    throw error
  }
}
export const getSourceConnection = (id: number) =>
  optionalSetting<SourceSystemConnectionRead>(`/source-systems/${id}/connection`)
export const getSourceSchedule = (id: number) =>
  optionalSetting<SourceSystemSyncScheduleRead>(`/source-systems/${id}/schedule`)

export interface SourceAssetOptions {
  types?: string[]
  containerId?: number
  search?: string
  status?: string
  offset?: number
  limit?: number
}
export function listSourceAssets(
  id: number,
  options: SourceAssetOptions = {},
  signal?: AbortSignal,
) {
  const params = new URLSearchParams({
    offset: String(options.offset ?? 0),
    limit: String(options.limit ?? 8),
  })
  for (const type of options.types ?? []) params.append('asset_type_codes', type)
  if (options.containerId) params.set('container_id', String(options.containerId))
  if (options.search) params.set('search', options.search)
  if (options.status) params.set('status', options.status)
  return request<SourceAssetPage>(
    `/source-systems/${id}/assets?${params}`,
    'GET',
    undefined,
    undefined,
    signal,
  )
}
export const listSourceContainers = (id: number) =>
  request<SourceContainerRead[]>(`/source-systems/${id}/asset-containers`, 'GET')
export function listSourceRelationships(id: number, search = '', offset = 0, limit = 8) {
  const params = new URLSearchParams({ search, offset: String(offset), limit: String(limit) })
  return request<SourceRelationshipPage>(`/source-systems/${id}/relationships?${params}`, 'GET')
}

// Source types are server-defined codes; unknown ones fall back to a humanized code so new platforms need no client change.
export function sourceTypeLabel(code: string, options: SourceTypeOption[] = []): string {
  if (code === 'mysql') return 'MySQL'
  const known = options.find((option) => option.code === code)
  if (known) return known.name
  return code
    .split('_')
    .filter(Boolean)
    .map((part) => part.charAt(0).toUpperCase() + part.slice(1))
    .join(' ')
}

// Only http(s) URLs may be rendered as links.
export function safeExternalUrl(value: string | null | undefined): string | null {
  if (!value) return null
  try {
    const url = new URL(value)
    return url.protocol === 'http:' || url.protocol === 'https:' ? url.href : null
  } catch {
    return null
  }
}

export function getSourceSystemManagementOptions(): Promise<SourceSystemManagementOptions> {
  // Canonical owner branches determine required creation choices on the server.
  return request<SourceSystemManagementOptions>('/source-systems/management-options', 'GET')
}

// Edit non-secret settings without requiring the API to return stored credentials.
export const updateSourceConnection = (id: number, data: SourceSystemConnectionUpdate) =>
  request<SourceSystemConnectionRead>(`/source-systems/${id}/connection`, 'PATCH', data)

// Runtime checks use the same write-only connection contract and separate SQL outcome.
export const testRuntimeLineage = (data: SourceSystemConnectionCreate, sourceId?: number) =>
  request<import('./generated/runtime_lineage_test_result').RuntimeLineageTestResult>(
    sourceId
      ? `/source-systems/${sourceId}/connection/runtime-lineage/test-draft`
      : '/source-systems/connection/runtime-lineage/test',
    'POST',
    data,
  )
