import { request } from './auth'
import type { AssetMovePage } from './generated/asset_move_page'
import type { AssetMovePreview } from './generated/asset_move_preview'
import type { AssetMoveRequest } from './generated/asset_move_request'
import type { AssetMoveResult } from './generated/asset_move_result'
import type { AssetMoveValidation } from './generated/asset_move_validation'
import type { AssetMoveValidationRequest } from './generated/asset_move_validation_request'
import type { AssetMoveItem } from './generated/asset_move_item'
import type { ScanQueueSource } from './generated/scan_queue_source'

// Inventory requests and page navigation share the same 25-row maintenance page.
export const MOVE_ASSET_PAGE_SIZE = 25

export function listMoveAssets(
  search: string,
  sourceId: number | null,
  kind: AssetMoveItem['kind'] | '',
  offset: number,
  signal?: AbortSignal,
) {
  // Search and exact totals cover the entire inventory, rather than a locally filtered page.
  const params = new URLSearchParams({
    search,
    offset: String(offset),
    limit: String(MOVE_ASSET_PAGE_SIZE),
  })
  if (sourceId !== null) params.set('source_id', String(sourceId))
  if (kind) params.set('kind', kind)
  return request<AssetMovePage>(
    `/source-asset-moves?${params}`,
    'GET',
    undefined,
    undefined,
    signal,
  )
}
export function searchMoveSources(search: string, activeOnly = false, signal?: AbortSignal) {
  // Remote search keeps both Source filters and destination selection bounded.
  return request<ScanQueueSource[]>(
    `/source-asset-moves/sources?${new URLSearchParams({ search, active_only: String(activeOnly) })}`,
    'GET',
    undefined,
    undefined,
    signal,
  )
}
export function previewAssetMove(assetIds: number[]) {
  // The server removes overlapping descendants and signs the reviewed population.
  return request<AssetMovePreview>('/source-asset-moves/preview', 'POST', { asset_ids: assetIds })
}
export function validateAssetMove(data: AssetMoveValidationRequest, signal?: AbortSignal) {
  // The destination check returns either readable conflicts or proof required by the actual move.
  return request<AssetMoveValidation>(
    '/source-asset-moves/validate',
    'POST',
    data,
    undefined,
    signal,
  )
}
export function moveAssets(data: AssetMoveRequest) {
  // Confirmation repeats all scope and conflict checks in the owning transaction.
  return request<AssetMoveResult>('/source-asset-moves', 'POST', data)
}
