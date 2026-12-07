import { request } from './auth'
import type { ProductPublicationDetail } from './generated/product_publication_detail'
import type { PublicationReleaseSummaryPage } from './generated/publication_release_summary_page'
import type { ReleaseYamlResponse } from './generated/release_yaml_response'
import type { PublicationValidation } from './generated/publication_validation'
import type { UiPublicationRequest } from './generated/ui_publication_request'
import type { ReleaseResponse } from './generated/release_response'
import type { DataProductResponse } from './generated/data_product_response'

export type {
  ProductPublicationDetail,
  PublicationReleaseSummaryPage,
  ReleaseYamlResponse,
  PublicationValidation,
  UiPublicationRequest,
}

export const getProductPublicationDetail = (id: number) =>
  request<ProductPublicationDetail>(`/data-products/${id}/publication-detail`, 'GET')

export const getReleaseSummaries = (id: number, offset = 0, limit = 20) =>
  request<PublicationReleaseSummaryPage>(
    `/data-products/${id}/release-summaries?offset=${offset}&limit=${limit}`,
    'GET',
  )

export const getPublicationYaml = (id: number, version: string) =>
  request<ReleaseYamlResponse>(
    `/data-products/${id}/releases/${encodeURIComponent(version)}/yaml`,
    'GET',
  )

export const validateUiPublication = (id: number, body: UiPublicationRequest) =>
  request<PublicationValidation>(`/data-products/${id}/ui-publications/validate`, 'POST', body)

export const publishUiPublication = (id: number, body: UiPublicationRequest) =>
  request<ReleaseResponse>(`/data-products/${id}/ui-publications`, 'POST', body)

export const createUiMajorProposal = (id: number, body: UiPublicationRequest) =>
  request<DataProductResponse>(`/data-products/${id}/ui-major-proposals`, 'POST', body)
