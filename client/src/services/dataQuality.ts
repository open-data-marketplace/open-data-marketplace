import { request } from './auth'
import type { DataQualityProductAssessment } from './generated/data_quality_product_assessment'
import type { DataQualityOverviewPage } from './generated/data_quality_overview_page'
import type { DataQualityDomainOverviewPage } from './generated/data_quality_domain_overview_page'
import type { DataQualityTrend } from './generated/data_quality_trend'
import type { AssetStatus } from './assets'
import type { DataQualityAssetSummary } from './generated/data_quality_asset_summary'
import type { DataQualityCheckPage } from './generated/data_quality_check_page'
import type { DataQualityCheckRead } from './generated/data_quality_check_read'
import type { DataQualityAssessmentPage } from './generated/data_quality_assessment_page'
import type { DataQualityResultPage } from './generated/data_quality_result_page'
import type { DataQualityResultRead } from './generated/data_quality_result_read'
import type { DataQualityExecutionPage } from './generated/data_quality_execution_page'
import type { DataQualityAssetAggregate } from './generated/data_quality_asset_aggregate'
import type { DataQualityScoreDetails } from './generated/data_quality_score_details'
import type { DataQualityCheckTrends } from './generated/data_quality_check_trends'
import type { DataQualityDatasetPage } from './generated/data_quality_dataset_page'
import type { DataQualityDatasetRead } from './generated/data_quality_dataset_read'
import type { DataQualityDatasetOwnerPage } from './generated/data_quality_dataset_owner_page'
export type { DataQualityDatasetPage, DataQualityDatasetRead }
export type { DataQualityCheckTrends } from './generated/data_quality_check_trends'
export type { DataQualityCheckPage } from './generated/data_quality_check_page'
export type { DataQualityScoreDetails } from './generated/data_quality_score_details'
export type { DataQualityAssetAggregate } from './generated/data_quality_asset_aggregate'

export type { DataQualityCheckRead } from './generated/data_quality_check_read'
export type { DataQualityResultRead } from './generated/data_quality_result_read'
export type { DataQualityAssessmentRead } from './generated/data_quality_assessment_read'

export type { DataQualityProductAssessment } from './generated/data_quality_product_assessment'
export type { DataQualityProductAsset } from './generated/data_quality_product_asset'
export type { DataQualityOverviewPage } from './generated/data_quality_overview_page'
export type { DataQualityDomainOverviewPage } from './generated/data_quality_domain_overview_page'
export type { DataQualityDomainOverviewItem } from './generated/data_quality_domain_overview_item'
export type { DataQualityDomainOverviewSummary } from './generated/data_quality_domain_overview_summary'
export type { DataQualityOverviewItem } from './generated/data_quality_overview_item'
export type { DataQualityOverviewSummary } from './generated/data_quality_overview_summary'
export type { DataQualityTrend } from './generated/data_quality_trend'
export type DataQualityRagStatus = 'green' | 'amber' | 'red' | 'unknown'
export type DataQualityOverviewSort =
  'name' | 'score' | 'coverage' | 'last_execution_at' | 'active_checks'
export type DataQualityDomainSort = 'name' | 'score'

export interface SodaDatasetCheckRead {
  id: string
  name: string
  description: string | null
  definition: string | null
  check_type: string | null
  source: string | null
  column: string | null
  evaluation_status: string | null
  last_check_run_time: string | null
  last_updated: string | null
  cloud_url: string | null
}

export interface SodaDatasetContractRead {
  id: string
  created: string | null
  last_updated: string | null
  contents: string | null
  cloud_url: string | null
}

export interface SodaDatasetScanRead {
  id: string
  state: string | null
  scan_type: string | null
  scan_reference: string | null
  scan_time: string | null
  started: string | null
  ended: string | null
  cloud_url: string | null
}

export interface SodaDatasetEvidenceRead {
  datasource_id: string
  datasource_name: string
  dataset_id: string
  dataset_qualified_name: string
  dataset_cloud_url: string | null
  checks: SodaDatasetCheckRead[]
  contracts: SodaDatasetContractRead[]
  scans: SodaDatasetScanRead[]
}

export interface DataQualityAssetSodaEvidenceRead {
  asset_id: number
  asset_qualified_name: string | null
  datasets: SodaDatasetEvidenceRead[]
}

export interface DataQualityDomainOverviewOptions {
  rootOnly?: boolean
  search?: string
  ragStatus?: DataQualityRagStatus
  sortBy?: DataQualityDomainSort
  sortDirection?: 'asc' | 'desc'
  offset?: number
  limit?: number
}

export function getDataQualityDomainOverview(
  options: DataQualityDomainOverviewOptions = {},
): Promise<DataQualityDomainOverviewPage> {
  const params = new URLSearchParams()
  if (options.rootOnly !== undefined) params.set('root_only', String(options.rootOnly))
  if (options.search) params.set('search', options.search)
  if (options.ragStatus) params.set('rag_status', options.ragStatus)
  if (options.sortBy) params.set('sort_by', options.sortBy)
  if (options.sortDirection) params.set('sort_direction', options.sortDirection)
  if (options.offset !== undefined) params.set('offset', String(options.offset))
  if (options.limit !== undefined) params.set('limit', String(options.limit))
  return request<DataQualityDomainOverviewPage>(`/data-quality/domains/overview?${params}`, 'GET')
}

export interface DataQualityOverviewOptions {
  sourceTypes?: string[]
  assetTypeId?: number
  sourceSystemId?: number
  dataDomainId?: number
  dataDomainIds?: number[]
  includeUnassignedDomains?: boolean
  statuses?: AssetStatus[]
  ragStatus?: DataQualityRagStatus
  search?: string
  searchCheckNames?: boolean
  monitoredOnly?: boolean
  sortBy?: DataQualityOverviewSort
  sortDirection?: 'asc' | 'desc'
  offset?: number
  limit?: number
}

export function getDataQualityOverview(
  options: DataQualityOverviewOptions = {},
): Promise<DataQualityOverviewPage> {
  const params = new URLSearchParams()
  for (const code of options.sourceTypes ?? []) params.append('source_types', code)
  if (options.assetTypeId !== undefined) params.set('asset_type_id', String(options.assetTypeId))
  if (options.sourceSystemId !== undefined)
    params.set('source_system_id', String(options.sourceSystemId))
  if (options.dataDomainId !== undefined) params.set('data_domain_id', String(options.dataDomainId))
  if (options.search) params.set('search', options.search)
  if (options.searchCheckNames !== undefined)
    params.set('search_check_names', String(options.searchCheckNames))
  if (options.monitoredOnly !== undefined)
    params.set('monitored_only', String(options.monitoredOnly))
  if (options.ragStatus) params.set('rag_status', options.ragStatus)
  if (options.sortBy) params.set('sort_by', options.sortBy)
  if (options.sortDirection) params.set('sort_direction', options.sortDirection)
  if (options.offset !== undefined) params.set('offset', String(options.offset))
  if (options.limit !== undefined) params.set('limit', String(options.limit))
  for (const status of options.statuses ?? []) params.append('statuses', status)
  // The selected Domains constrain inventory counts and quality evidence on the server.
  for (const id of options.dataDomainIds ?? []) params.append('data_domain_ids', String(id))
  if (options.includeUnassignedDomains) params.set('include_unassigned_domains', 'true')
  return request<DataQualityOverviewPage>(`/data-quality/overview?${params}`, 'GET')
}

export interface DatasetInventoryOptions {
  search?: string
  qualityStatus?: DataQualityDatasetRead['quality_status']
  dataDomainId?: number
  dataDomainIds?: number[]
  sourceSystemId?: number
  ownerId?: number
  sortBy?: 'name' | 'last_scan_at'
  sortDirection?: 'asc' | 'desc'
  offset?: number
  limit?: number
}

export function getQualityDatasets(options: DatasetInventoryOptions = {}) {
  const params = new URLSearchParams()
  for (const [key, value] of Object.entries({
    search: options.search,
    quality_status: options.qualityStatus,
    data_domain_id: options.dataDomainId,
    source_system_id: options.sourceSystemId,
    owner_id: options.ownerId,
    sort_by: options.sortBy,
    sort_direction: options.sortDirection,
    offset: options.offset,
    limit: options.limit,
  }))
    if (value !== undefined) params.set(key, String(value))
  // The selected Domains constrain inventory counts and quality evidence on the server.
  for (const id of options.dataDomainIds ?? []) params.append('data_domain_ids', String(id))
  return request<DataQualityDatasetPage>(`/data-quality/datasets?${params}`, 'GET')
}

export function getQualityDatasetOwners(search = '', ownerId?: number, signal?: AbortSignal) {
  const params = new URLSearchParams({ search, limit: '25' })
  if (ownerId !== undefined) params.set('owner_id', String(ownerId))
  return request<DataQualityDatasetOwnerPage>(
    `/data-quality/datasets/owners?${params}`,
    'GET',
    undefined,
    undefined,
    signal,
  )
}

export function getDataQualityTrend(
  options: Pick<
    DataQualityOverviewOptions,
    'assetTypeId' | 'sourceSystemId' | 'dataDomainId' | 'dataDomainIds' | 'statuses' | 'search'
  > = {},
): Promise<DataQualityTrend> {
  const params = new URLSearchParams()
  if (options.assetTypeId !== undefined) params.set('asset_type_id', String(options.assetTypeId))
  if (options.sourceSystemId !== undefined)
    params.set('source_system_id', String(options.sourceSystemId))
  if (options.dataDomainId !== undefined) params.set('data_domain_id', String(options.dataDomainId))
  if (options.search) params.set('search', options.search)
  for (const status of options.statuses ?? []) params.append('statuses', status)
  // The selected Domains constrain inventory counts and quality evidence on the server.
  for (const id of options.dataDomainIds ?? []) params.append('data_domain_ids', String(id))
  return request<DataQualityTrend>(`/data-quality/trend?${params}`, 'GET')
}

export function getDataProductQualityAssessment(
  productId: number,
): Promise<DataQualityProductAssessment> {
  return request<DataQualityProductAssessment>(
    `/data-quality/products/${productId}/assessment`,
    'GET',
  )
}

export const getAssetQuality = (assetId: number) =>
  request<DataQualityAssetSummary>(`/assets/${assetId}/data-quality?limit=1`, 'GET')

export const getAssetSodaEvidence = (assetId: number) =>
  request<DataQualityAssetSodaEvidenceRead>(`/data-quality/assets/${assetId}/soda-evidence`, 'GET')

export const getDataQualityScoreDetails = (assetId: number, offset = 0) =>
  request<DataQualityScoreDetails>(
    `/data-quality/assets/${assetId}/score-details?limit=5${offset ? `&offset=${offset}` : ''}`,
    'GET',
  )

export const getAssetQualityAggregate = (assetId: number, offset = 0) =>
  request<DataQualityAssetAggregate>(
    `/assets/${assetId}/data-quality/aggregate?offset=${offset}&limit=10`,
    'GET',
  )

export type CheckOutcome = DataQualityResultRead['outcome'] | 'not_evaluated'
export function getAssetQualityChecks(
  assetId: number,
  options: {
    search?: string
    outcome?: CheckOutcome | ''
    checkType?: string
    severity?: CheckInventoryOptions['severity']
    checkLevel?: 'direct' | 'column'
    includeDescendants?: boolean
    offset: number
  },
) {
  const params = new URLSearchParams({
    asset_id: String(assetId),
    status: 'active',
    offset: String(options.offset),
    limit: '10',
  })
  if (options.search) params.set('search', options.search)
  if (options.outcome) params.set('latest_outcome', options.outcome)
  if (options.checkType) params.set('check_type', options.checkType)
  if (options.severity) params.set('severity', options.severity)
  if (options.checkLevel) params.set('check_level', options.checkLevel)
  if (options.includeDescendants) params.set('include_descendants', 'true')
  return request<DataQualityCheckPage>(`/data-quality/checks?${params}`, 'GET')
}

export const getAssetQualityHistory = (assetId: number, offset = 0) =>
  request<DataQualityAssessmentPage>(
    `/data-quality/assets/${assetId}/history?offset=${offset}&limit=10`,
    'GET',
  )

export const getAssetQualityTrend = (
  assetId: number,
  days: 30 | 90 = 30,
  includeDescendants = false,
) =>
  request<DataQualityTrend>(
    `/data-quality/trend?asset_id=${assetId}&days=${days}${includeDescendants ? '&include_descendants=true' : ''}`,
    'GET',
  )

// Related Business Rules open the same full Check evidence as the quality catalogue.
export const getQualityCheck = (id: number) =>
  request<DataQualityCheckRead>(`/data-quality/checks/${id}`, 'GET')

export const getCheckResultHistory = (checkId: number, offset = 0) =>
  request<DataQualityResultPage>(
    `/data-quality/checks/${checkId}/results?offset=${offset}&limit=10`,
    'GET',
  )

export type CheckSort = 'name' | 'outcome' | 'severity' | 'last_execution_at' | 'asset' | 'domain'
export interface CheckInventoryOptions {
  limit?: number
  search?: string
  dataDomainId?: number
  dataDomainIds?: number[]
  sourceSystemId?: number
  assetTypeId?: number
  checkType?: string
  severity?: 'low' | 'medium' | 'high' | 'critical'
  outcome?: CheckOutcome
  status?: 'active' | 'inactive' | 'deprecated'
  sortBy?: CheckSort
  sortDirection?: 'asc' | 'desc'
  offset?: number
}
export function getQualityChecks(options: CheckInventoryOptions = {}) {
  const params = new URLSearchParams({
    status: options.status ?? 'active',
    limit: String(options.limit ?? 25),
  })
  for (const [key, value] of Object.entries({
    search: options.search,
    data_domain_id: options.dataDomainId,
    source_system_id: options.sourceSystemId,
    asset_type_id: options.assetTypeId,
    check_type: options.checkType,
    severity: options.severity,
    latest_outcome: options.outcome,
    sort_by: options.sortBy,
    sort_direction: options.sortDirection,
    offset: options.offset,
  }))
    if (value !== undefined) params.set(key, String(value))
  // The selected Domains constrain inventory counts and quality evidence on the server.
  for (const id of options.dataDomainIds ?? []) params.append('data_domain_ids', String(id))
  return request<DataQualityCheckPage>(`/data-quality/checks?${params}`, 'GET')
}
export function getCheckTrends(checkIds: number[], days: 7 | 30 | 90 = 30, recentLimit?: 8) {
  const params = new URLSearchParams({ days: String(days) })
  for (const id of checkIds) params.append('check_ids', String(id))
  if (recentLimit !== undefined) params.set('recent_limit', String(recentLimit))
  return request<DataQualityCheckTrends>(`/data-quality/checks/trends?${params}`, 'GET')
}
export function getCheckHistoryInPeriod(
  checkId: number,
  offset: number,
  fromDate: string,
  toDate: string,
) {
  const params = new URLSearchParams({
    offset: String(offset),
    limit: '10',
    from_date: fromDate,
    to_date: toDate,
  })
  return request<DataQualityResultPage>(`/data-quality/checks/${checkId}/results?${params}`, 'GET')
}

export const getAssetQualityExecutions = (
  assetId: number,
  offset = 0,
  includeDescendants = false,
) =>
  request<DataQualityExecutionPage>(
    `/data-quality/executions?asset_id=${assetId}&offset=${offset}&limit=5${includeDescendants ? '&include_descendants=true' : ''}`,
    'GET',
  )
