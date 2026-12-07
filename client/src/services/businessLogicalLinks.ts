import { request } from './auth'
import type { BusinessLogicalEditor } from './generated/business_logical_editor'
import type { BusinessLogicalOption } from './generated/business_logical_option'
import type { BusinessLogicalUpdate } from './generated/business_logical_update'

// The business editor uses the same canonical logical mapping as the logical concept editor.
export const getBusinessLogicalEditor = (termId: number, signal?: AbortSignal) =>
  request<BusinessLogicalEditor>(
    `/business-terms/${termId}/logical-link`,
    'GET',
    undefined,
    undefined,
    signal,
  )

// Scope and search are server filters; neither adds another relationship or changes imported fields.
export function searchBusinessLogicalOptions(
  termId: number,
  layer: 'model' | 'logical',
  search: string,
  signal?: AbortSignal,
  modelId?: number | null,
) {
  const query = new URLSearchParams({ layer, search })
  if (modelId != null) query.set('model_id', String(modelId))
  return request<BusinessLogicalOption[]>(
    `/business-terms/${termId}/logical-link/options?${query}`,
    'GET',
    undefined,
    undefined,
    signal,
  )
}

// Saving a representation leaves business revisions and physical implementations unchanged.
export const updateBusinessLogicalLink = (termId: number, data: BusinessLogicalUpdate) =>
  request<BusinessLogicalEditor>(`/business-terms/${termId}/logical-link`, 'PUT', data)
