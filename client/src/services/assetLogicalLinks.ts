import { request } from './auth'
import type { LogicalRepresentationEditor } from './generated/logical_representation_editor'
import type { LogicalRepresentationOption } from './generated/logical_representation_option'
import type { LogicalRepresentationUpdate } from './generated/logical_representation_update'

// The Asset editor uses the same canonical logical mapping as the logical concept editor.
export const getAssetLogicalEditor = (assetId: number, signal?: AbortSignal) =>
  request<LogicalRepresentationEditor>(
    `/data-assets/${assetId}/logical-link`,
    'GET',
    undefined,
    undefined,
    signal,
  )

// Scope and search are server filters; neither adds another relationship or changes imported fields.
export function searchAssetLogicalOptions(
  assetId: number,
  layer: 'model' | 'logical',
  search: string,
  signal?: AbortSignal,
  modelId?: number | null,
) {
  const query = new URLSearchParams({ layer, search })
  if (modelId != null) query.set('model_id', String(modelId))
  return request<LogicalRepresentationOption[]>(
    `/data-assets/${assetId}/logical-link/options?${query}`,
    'GET',
    undefined,
    undefined,
    signal,
  )
}

// Saving a representation leaves Asset metadata and business associations unchanged.
export const updateAssetLogicalLink = (assetId: number, data: LogicalRepresentationUpdate) =>
  request<LogicalRepresentationEditor>(`/data-assets/${assetId}/logical-link`, 'PUT', data)
