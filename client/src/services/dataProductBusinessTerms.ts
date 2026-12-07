import { request } from './auth'
import type { DataProductBusinessTermLinkRequest } from './generated/data_product_business_term_link_request'
import type { DataProductBusinessTerm as DataProductBusinessTermResponse } from './generated/data_product_business_term_response'
import type { BusinessTerm } from './generated/business_term'

export type DataProductBusinessTerm = DataProductBusinessTermResponse

export async function listAvailableDataProductBusinessTerms(
  productId: number,
): Promise<BusinessTerm[]> {
  // Load only terms from the saved Product's domain, with filtering before each page.
  const terms: BusinessTerm[] = []
  const pageSize = 100
  for (let offset = 0; ; offset += pageSize) {
    const page = await request<BusinessTerm[]>(
      `/data-products/${productId}/available-business-terms?offset=${offset}&limit=${pageSize}`,
      'GET',
    )
    terms.push(...page)
    if (page.length < pageSize) return terms
  }
}

export function listDataProductBusinessTerms(
  productId: number,
  includeRetired = false,
): Promise<DataProductBusinessTerm[]> {
  const query = includeRetired ? '?include_retired=true' : ''
  return request<DataProductBusinessTerm[]>(
    `/data-products/${productId}/business-terms${query}`,
    'GET',
  )
}

export function linkDataProductBusinessTerm(
  productId: number,
  businessTermId: number,
): Promise<DataProductBusinessTerm> {
  const data: DataProductBusinessTermLinkRequest = { business_term_id: businessTermId }
  return request<DataProductBusinessTerm>(
    `/data-products/${productId}/business-terms`,
    'POST',
    data,
  )
}

export function unlinkDataProductBusinessTerm(
  productId: number,
  link: Pick<DataProductBusinessTerm, 'business_term_id' | 'row_version'>,
): Promise<void> {
  return request<void>(
    `/data-products/${productId}/business-terms/${link.business_term_id}`,
    'DELETE',
    undefined,
    { 'If-Match': `"${link.row_version}"` },
  )
}

export function restoreDataProductBusinessTerm(
  productId: number,
  link: Pick<DataProductBusinessTerm, 'business_term_id' | 'row_version'>,
): Promise<DataProductBusinessTerm> {
  return request<DataProductBusinessTerm>(
    `/data-products/${productId}/business-terms/${link.business_term_id}/restore`,
    'POST',
    undefined,
    { 'If-Match': `"${link.row_version}"` },
  )
}
