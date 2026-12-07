import { request } from './auth'
import type { BusinessValueCreate } from './generated/business_value_create'
import type { BusinessValuePatch } from './generated/business_value_patch'
import type { BusinessValueResponse } from './generated/business_value_response'
import type { BusinessValueSuggestions } from './generated/business_value_suggestions'
import type { BusinessValueSuggestionRequest } from './generated/business_value_suggestion_request'

export type { BusinessValueCreate, BusinessValuePatch, BusinessValueResponse }

export function listBusinessValues(useCaseId: number, signal?: AbortSignal) {
  // Read benefits from their immutable Use Case parent.
  return request<BusinessValueResponse[]>(
    `/use-cases/${useCaseId}/business-values`,
    'GET',
    undefined,
    undefined,
    signal,
  )
}

export function createBusinessValue(useCaseId: number, value: BusinessValueCreate) {
  // Only an explicit form submission persists a manual or AI-assisted benefit.
  return request<BusinessValueResponse>(`/use-cases/${useCaseId}/business-values`, 'POST', value)
}

export function updateBusinessValue(value: BusinessValueResponse, changes: BusinessValuePatch) {
  // Preserve the exact version the editor reviewed to prevent lost concurrent edits.
  return request<BusinessValueResponse>(`/business-values/${value.id}`, 'PATCH', changes, {
    'If-Match': `"${value.row_version}"`,
  })
}

export function deleteBusinessValue(value: BusinessValueResponse) {
  // A stale removal must leave a newer benefit intact.
  return request<void>(`/business-values/${value.id}`, 'DELETE', undefined, {
    'If-Match': `"${value.row_version}"`,
  })
}

export function suggestBusinessValues(
  useCaseId: number,
  data: BusinessValueSuggestionRequest,
  signal?: AbortSignal,
) {
  // Suggestions are transient validated proposals, never a create request.
  return request<BusinessValueSuggestions>(
    `/use-cases/${useCaseId}/business-values/suggest`,
    'POST',
    data,
    undefined,
    signal,
  )
}
