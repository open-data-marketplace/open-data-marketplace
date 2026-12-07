import { request } from './auth'
import type { LinkedTermAssetPage } from './generated/linked_term_asset_page'

// The authenticated and public overview routes expose the same read-only projection.
export function listLinkedTermAssets(
  termId: number,
  offset: number,
  limit: number,
  signal?: AbortSignal,
) {
  return request<LinkedTermAssetPage>(
    `/business-terms/${termId}/linked-assets?offset=${offset}&limit=${limit}`,
    'GET',
    undefined,
    undefined,
    signal,
  )
}
