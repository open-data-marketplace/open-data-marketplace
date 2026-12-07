import { request } from './auth'
import type { UseCasePage } from './generated/use_case_page'
import type { UseCaseResponse } from './generated/use_case_response'
import type { UseCaseWrite as UseCaseRequest } from './generated/use_case_write'
import type { UseCaseDetailResponse } from './generated/use_case_detail_response'
import type { UseCaseContractDataProductPage } from './generated/use_case_contract_data_product_page'

export type { UseCaseDetailResponse, UseCaseContractDataProductPage }

export type UseCase = UseCaseResponse
export type UseCaseSort = 'recent' | 'name-asc' | 'name-desc'

export interface UseCaseListOptions {
  search: string
  sort: UseCaseSort
  offset: number
  limit: number
  domainIds?: string[]
  statuses?: string[]
  types?: string[]
  strategicImportances?: string[]
  strategicDrivers?: string[]
}

export function listUseCases(options: UseCaseListOptions): Promise<UseCasePage> {
  const params = new URLSearchParams({
    search: options.search,
    sort: options.sort,
    offset: String(options.offset),
    limit: String(options.limit),
  })
  for (const id of options.domainIds ?? []) params.append('domain_ids', id)
  for (const status of options.statuses ?? []) params.append('statuses', status)
  for (const type of options.types ?? []) params.append('types', type)
  for (const value of options.strategicImportances ?? [])
    params.append('strategic_importances', value)
  for (const value of options.strategicDrivers ?? []) params.append('strategic_drivers', value)
  return request<UseCasePage>(`/use-cases?${params}`, 'GET')
}

export async function listAllUseCases(): Promise<UseCase[]> {
  const useCases: UseCase[] = []
  const pageSize = 100
  for (let offset = 0; ; offset += pageSize) {
    const page = await listUseCases({ search: '', sort: 'recent', offset, limit: pageSize })
    useCases.push(...page.items)
    if (useCases.length >= page.total) return useCases
  }
}

export const getUseCase = (id: number) => request<UseCaseDetailResponse>(`/use-cases/${id}`, 'GET')

export const listUseCaseContractDataProducts = (id: number, offset = 0, limit = 5) =>
  request<UseCaseContractDataProductPage>(
    `/use-cases/${id}/contract-data-products?offset=${offset}&limit=${limit}`,
    'GET',
  )

export type UseCaseStatus = UseCaseResponse['status']
export type UseCaseType = UseCaseResponse['type']
export const useCaseStatusLabels: Record<UseCaseStatus, string> = {
  proposed: 'Proposed',
  active: 'Active',
  retired: 'Retired',
}
export const useCaseTypeLabels: Record<UseCaseType, string> = {
  offensive: 'Offensive',
  defensive: 'Defensive',
}
// Editor forms always select a status; transport calls also accept the API's create default.
export type UseCaseWrite = UseCaseRequest & { status: UseCaseStatus }

export const createUseCase = (data: UseCaseRequest) =>
  request<UseCaseResponse>('/use-cases', 'POST', data)

export const updateUseCase = (id: number, data: UseCaseRequest) =>
  request<UseCaseResponse>(`/use-cases/${id}`, 'PUT', data)

// Prepare narrative fields without creating a Use Case or changing ownership metadata.
export const validateUseCaseContext = (
  data: import('./generated/use_case_context_request').UseCaseContextRequest,
  signal?: AbortSignal,
) =>
  request<import('./generated/use_case_context_draft').UseCaseContextDraft>(
    '/use-cases/validate-context',
    'POST',
    data,
    undefined,
    signal,
  )

// Registered motivations and partial assessments use the generated FastAPI contract.
export const getStrategicDrivers = () =>
  request<import('./generated/strategic_driver_response').StrategicDriverResponse[]>(
    '/use-cases/strategic-drivers',
    'GET',
  )
// Cards and List share one server-scoped portfolio response; cancellation prevents stale filter results.
export type UseCaseOverviewSort = import('./generated/overview_sort').OverviewSort
export type UseCaseOverviewPage = import('./generated/use_case_overview_page').UseCaseOverviewPage
export type UseCaseOverviewItem = import('./generated/use_case_overview_item').UseCaseOverviewItem
export function getUseCaseOverview(
  options: Omit<UseCaseListOptions, 'sort'> & {
    sort: UseCaseOverviewSort
    qualityStatuses?: string[]
    businessValues?: string[]
  },
  signal?: AbortSignal,
): Promise<UseCaseOverviewPage> {
  const params = new URLSearchParams({
    search: options.search,
    sort: options.sort,
    offset: String(options.offset),
    limit: String(options.limit),
  })
  for (const [name, values] of Object.entries({
    domain_ids: options.domainIds,
    statuses: options.statuses,
    types: options.types,
    strategic_importances: options.strategicImportances,
    strategic_drivers: options.strategicDrivers,
    quality_statuses: options.qualityStatuses,
    business_values: options.businessValues,
  })) {
    for (const value of values ?? []) params.append(name, value)
  }
  return request<UseCaseOverviewPage>(
    `/use-cases/overview?${params}`,
    'GET',
    undefined,
    undefined,
    signal,
  )
}
