import { request } from './auth'
import type { DataUseContractCreate } from './generated/data_use_contract_create'
import type { DataUseContractRequest } from './generated/data_use_contract_request'
import type { RequestScopePreview } from './generated/request_scope_preview'
import type { DataUseContractResponse } from './generated/data_use_contract_response'
import type { DataUseContractOverviewPage } from './generated/data_use_contract_overview_page'
import type { DataUseContractOverviewItem } from './generated/data_use_contract_overview_item'
import type { DataUseContractSummary } from './generated/data_use_contract_summary'
import type { DataUseContractPendingReviewPage } from './generated/data_use_contract_pending_review_page'
import type { DataUseContractMyPendingReview } from './generated/data_use_contract_my_pending_review'
import type { DataUseContractCompletedReviewPage } from './generated/data_use_contract_completed_review_page'
import type { DataUseContractMyCompletedReview } from './generated/data_use_contract_my_completed_review'
import type { DataUseContractReviewSummary } from './generated/data_use_contract_review_summary'
import type { DataUseContractApproveRequest } from './generated/data_use_contract_approve_request'
import type { DataUseContractAdminApproveRequest } from './generated/data_use_contract_admin_approve_request'
import type { DataUseContractRejectRequest } from './generated/data_use_contract_reject_request'
import type { DataUseContractDetailResponse } from './generated/data_use_contract_detail_response'
import type { DataUseContractDeployedViews } from './generated/data_use_contract_deployed_views'

export type {
  DataUseContractCreate,
  DataUseContractResponse,
  DataUseContractOverviewPage,
  DataUseContractOverviewItem,
  DataUseContractSummary,
}
export type {
  DataUseContractPendingReviewPage,
  DataUseContractMyPendingReview,
  DataUseContractCompletedReviewPage,
  DataUseContractMyCompletedReview,
  DataUseContractReviewSummary,
}
export type { DataUseContractDetailResponse }

export type DataUseContractStatus = DataUseContractOverviewItem['status']
export type ContractSortField =
  'submitted_at' | 'start_date' | 'end_date' | 'status' | 'last_activity_at'
export interface ContractOverviewOptions {
  search: string
  status: DataUseContractStatus | null
  useCaseId: number | null
  domainId: number | null
  domainIds?: number[]
  odcsState?: NonNullable<DataUseContractOverviewItem['odcs']>['workflow_state']
  view?: 'all' | 'reviews' | 'requests' | 'approved'
  dataProductId?: number
  page: number
  pageSize: number
  sortBy: ContractSortField
  sortDirection: 'asc' | 'desc'
}

// Review the complete product projection without producing a contract or owner tasks.
export const previewDataUseContractScope = (data: DataUseContractCreate, signal: AbortSignal) =>
  request<RequestScopePreview>('/data-use-contracts/request-scope', 'POST', data, undefined, signal)

export const createDataUseContract = (data: DataUseContractRequest, key?: string) =>
  request<DataUseContractResponse>(
    '/data-use-contracts',
    'POST',
    data,
    key ? { 'Idempotency-Key': key } : undefined,
  )

export const getDataUseContract = (id: number) =>
  request<DataUseContractDetailResponse>(`/data-use-contracts/${id}`, 'GET')

export const getDataUseContractDeployedViews = (id: number, signal: AbortSignal) =>
  request<DataUseContractDeployedViews | null>(
    `/data-use-contracts/${id}/deployment/views`,
    'GET',
    undefined,
    undefined,
    signal,
  )

// An administrator can requeue deployment without editing the approved contract.
export const retryDataUseContractDeployment = (id: number) =>
  request<void>(`/data-use-contracts/${id}/deployment/retry`, 'POST')

export const deleteDataUseContract = (id: number) =>
  request<void>(`/data-use-contracts/${id}`, 'DELETE')

export function listDataUseContracts(options: ContractOverviewOptions, requestedByMe: boolean) {
  const params = new URLSearchParams({
    search: options.search,
    page: String(options.page),
    page_size: String(options.pageSize),
    sort_by: options.sortBy,
    sort_direction: options.sortDirection,
  })
  if (options.status) params.set('status', options.status)
  if (options.odcsState) params.set('odcs_state', options.odcsState)
  if (options.view === 'reviews') params.set('pending_my_approval', 'true')
  if (options.view === 'approved') params.set('status', 'approved')
  if (options.useCaseId) params.set('use_case_id', String(options.useCaseId))
  // Legacy single-Domain links and several selected Domains use the same filtered catalogue.
  const domains = options.domainIds ?? (options.domainId ? [options.domainId] : [])
  if (domains.length === 1) params.set('domain_id', String(domains[0]))
  else for (const id of domains) params.append('domain_ids', String(id))
  if (options.dataProductId) params.set('data_product_id', String(options.dataProductId))
  if (requestedByMe || options.view === 'requests') params.set('requested_by_me', 'true')
  return request<DataUseContractOverviewPage>(`/data-use-contracts?${params}`, 'GET')
}

export const getDataUseContractSummary = (requestedByMe: boolean) =>
  request<DataUseContractSummary>(
    `/data-use-contracts/summary${requestedByMe ? '?requested_by_me=true' : ''}`,
    'GET',
  )

export interface PendingReviewOptions {
  search: string
  domainId: number | null
  domainIds?: number[]
  page: number
  pageSize: number
  sortBy: 'submitted_at' | 'start_date'
  sortDirection: 'asc' | 'desc'
}

export function listMyPendingReviews(options: PendingReviewOptions) {
  const params = new URLSearchParams({
    search: options.search,
    page: String(options.page),
    page_size: String(options.pageSize),
    sort_by: options.sortBy,
    sort_direction: options.sortDirection,
  })
  // Legacy single-Domain links and several selected Domains use the same filtered catalogue.
  const domains = options.domainIds ?? (options.domainId ? [options.domainId] : [])
  if (domains.length === 1) params.set('domain_id', String(domains[0]))
  else for (const id of domains) params.append('domain_ids', String(id))
  return request<DataUseContractPendingReviewPage>(
    `/data-use-contracts/pending-reviews/me?${params}`,
    'GET',
  )
}

export const listMyCompletedReviews = (page = 1, pageSize = 5) =>
  request<DataUseContractCompletedReviewPage>(
    `/data-use-contracts/completed-reviews/me?page=${page}&page_size=${pageSize}`,
    'GET',
  )

export const getMyReviewSummary = () =>
  request<DataUseContractReviewSummary>('/data-use-contracts/reviews/me/summary', 'GET')
export const approveDataUseContractProduct = (
  contractId: number,
  productId: number,
  data: DataUseContractApproveRequest,
) =>
  request<DataUseContractResponse>(
    `/data-use-contracts/${contractId}/data-products/${productId}/approve`,
    'POST',
    data,
  )
export const adminApproveDataUseContractProduct = (
  contractId: number,
  productId: number,
  data: DataUseContractAdminApproveRequest,
) =>
  request<DataUseContractResponse>(
    `/data-use-contracts/${contractId}/data-products/${productId}/admin-approve`,
    'POST',
    data,
  )
export const rejectDataUseContractProduct = (
  contractId: number,
  productId: number,
  data: DataUseContractRejectRequest,
) =>
  request<DataUseContractResponse>(
    `/data-use-contracts/${contractId}/data-products/${productId}/reject`,
    'POST',
    data,
  )
