import { request } from './auth'
import type { DrilldownPage } from './generated/drilldown_page'
import type { Overview } from './generated/overview'
import type { RecordExplanation } from './generated/record_explanation'
import type { GovernanceContext } from './generated/governance_context'
import type { ContextSection } from './generated/context_section'
import type { CoverageOverview } from './generated/coverage_overview'
import type { CoveragePage } from './generated/coverage_page'
import type { CoverageAssetPage } from './generated/coverage_asset_page'

export interface MaturityOverviewOptions {
  domainIds: readonly number[]
  domainScope: 'direct' | 'descendants'
  includeEnterpriseShared?: boolean
  includeUnassigned?: boolean
}

export interface MaturityRecordsOptions extends MaturityOverviewOptions {
  population: 'numerator' | 'denominator'
  page: number
  pageSize: number
  domainId?: number
  bucket?: 'enterprise_shared' | 'unassigned'
  sourceSystemIds?: readonly number[]
  sourceUnassigned?: boolean
}

function scopeParameters(options: MaturityOverviewOptions): URLSearchParams {
  // Every maturity read states its domain scope, even when it has no selected domains.
  const params = new URLSearchParams()
  for (const id of options.domainIds) params.append('domain_ids', String(id))
  params.set('domain_scope', options.domainScope)
  if (options.includeEnterpriseShared !== undefined)
    params.set('include_enterprise_shared', String(options.includeEnterpriseShared))
  if (options.includeUnassigned !== undefined)
    params.set('include_unassigned', String(options.includeUnassigned))
  return params
}

export function getMaturityOverview(
  options: MaturityOverviewOptions,
  signal?: AbortSignal,
): Promise<Overview> {
  return request<Overview>(
    `/data-management-maturity/overview?${scopeParameters(options)}`,
    'GET',
    undefined,
    undefined,
    signal,
  )
}

export function getCoverageOverview(
  options: MaturityOverviewOptions,
  signal?: AbortSignal,
): Promise<CoverageOverview> {
  return request<CoverageOverview>(
    `/data-management-maturity/coverage/overview?${scopeParameters(options)}`,
    'GET',
    undefined,
    undefined,
    signal,
  )
}

export function getCoverageRecords(
  key: CoveragePage['key'],
  options: MaturityOverviewOptions & {
    classification?: CoveragePage['classification']
    gapsOnly?: boolean
    domainId?: number
    bucket?: 'enterprise_shared' | 'unassigned'
    page: number
  },
  signal?: AbortSignal,
): Promise<CoveragePage> {
  const params = scopeParameters(options)
  if (options.classification) params.set('classification', options.classification)
  if (options.gapsOnly) params.set('gaps_only', 'true')
  if (options.domainId) params.set('domain_id', String(options.domainId))
  if (options.bucket) params.set('bucket', options.bucket)
  params.set('page', String(options.page))
  return request<CoveragePage>(
    `/data-management-maturity/coverage/${key}/records?${params}`,
    'GET',
    undefined,
    undefined,
    signal,
  )
}

export function getCoverageParentAssets(
  key: Exclude<CoveragePage['key'], 'data_assets_without_active_checks'>,
  parentId: number,
  page: number,
  covered?: boolean,
  signal?: AbortSignal,
): Promise<CoverageAssetPage> {
  const params = new URLSearchParams({ page: String(page) })
  if (covered !== undefined) params.set('covered', String(covered))
  return request<CoverageAssetPage>(
    `/data-management-maturity/coverage/${key}/records/${parentId}/assets?${params}`,
    'GET',
    undefined,
    undefined,
    signal,
  )
}

export function getMaturityRecords(
  key: DrilldownPage['definition']['key'],
  options: MaturityRecordsOptions,
  signal?: AbortSignal,
): Promise<DrilldownPage> {
  const params = scopeParameters(options)
  params.set('population', options.population)
  params.set('page', String(options.page))
  params.set('page_size', String(options.pageSize))
  if (options.domainId !== undefined) params.set('domain_id', String(options.domainId))
  if (options.bucket !== undefined) params.set('bucket', options.bucket)
  for (const id of options.sourceSystemIds ?? []) params.append('source_system_ids', String(id))
  if (options.sourceUnassigned !== undefined)
    params.set('source_unassigned', String(options.sourceUnassigned))
  return request<DrilldownPage>(
    `/data-management-maturity/kpis/${key}/records?${params}`,
    'GET',
    undefined,
    undefined,
    signal,
  )
}

export function getMaturityExplanation(
  key: DrilldownPage['definition']['key'],
  entityId: number,
  offset: number,
  limit: number,
  signal: AbortSignal,
): Promise<RecordExplanation> {
  return request(
    `/data-management-maturity/kpis/${key}/records/${entityId}/explanation?offset=${offset}&limit=${limit}`,
    'GET',
    undefined,
    undefined,
    signal,
  )
}

export function getGovernanceContext(
  entityType: GovernanceContext['entity']['entity_type'],
  entityId: number,
  sections: ContextSection['name'][],
  offset: number,
  limit: number,
  signal: AbortSignal,
): Promise<GovernanceContext> {
  const params = new URLSearchParams({ offset: String(offset), limit: String(limit) })
  for (const section of sections) params.append('sections', section)
  return request(
    `/data-management-maturity/entities/${entityType}/${entityId}/context?${params}`,
    'GET',
    undefined,
    undefined,
    signal,
  )
}
