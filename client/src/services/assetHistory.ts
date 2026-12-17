import { request } from './auth'
import type { AssetHistoryPage } from './generated/asset_history_page'

export function getAssetHistory(id: number, filters: URLSearchParams, signal: AbortSignal) {
  // Use the signed-in catalogue API for every source technology.
  return request<AssetHistoryPage>(
    `/assets/${id}/history?${filters}`,
    'GET',
    undefined,
    undefined,
    signal,
  )
}
