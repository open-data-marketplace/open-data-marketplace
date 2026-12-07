import { request } from './auth'
import type { AssetTypeCreate } from './generated/asset_type_create'
import type { AssetTypeListItem } from './generated/asset_type_list_item'
import type { AssetTypePage } from './generated/asset_type_page'
import type { AssetTypeRead } from './generated/asset_type_read'
import type { AssetTypeUpdate } from './generated/asset_type_update'

export type AssetType = AssetTypeRead
export type AssetTypeListEntry = AssetTypeListItem
export type { AssetTypeCreate, AssetTypeUpdate }

export type AssetTypeSortKey =
  'name' | 'code' | 'asset_count' | 'is_active' | 'is_system_default' | 'sort_order'

export interface AssetTypeListOptions {
  search?: string
  active?: boolean
  systemDefault?: boolean
  sortBy?: AssetTypeSortKey
  sortDirection?: 'asc' | 'desc'
  offset?: number
  limit?: number
}

export function listAssetTypes(options: AssetTypeListOptions = {}): Promise<AssetTypePage> {
  const params = new URLSearchParams({ include_inactive: 'true' })
  if (options.search) params.set('search', options.search)
  if (options.active !== undefined) params.set('active', String(options.active))
  if (options.systemDefault !== undefined)
    params.set('system_default', String(options.systemDefault))
  if (options.sortBy) params.set('sort_by', options.sortBy)
  if (options.sortDirection) params.set('sort_direction', options.sortDirection)
  if (options.offset !== undefined) params.set('offset', String(options.offset))
  if (options.limit !== undefined) params.set('limit', String(options.limit))
  return request<AssetTypePage>(`/asset-types?${params}`, 'GET')
}

export async function listAllAssetTypes(): Promise<AssetType[]> {
  const items: AssetType[] = []
  // Each page supplies the current total while all asset type options are loaded.
  let total: number
  do {
    const page = await listAssetTypes({ offset: items.length, limit: 100, sortBy: 'name' })
    if (!page.items.length && items.length < page.total)
      throw new Error('Asset Types changed while loading. Retry loading the options.')
    items.push(...page.items)
    total = page.total
  } while (items.length < total)
  return items
}

export const createAssetType = (data: AssetTypeCreate) =>
  request<AssetTypeRead>('/asset-types', 'POST', data)

export const updateAssetType = (id: number, data: AssetTypeUpdate) =>
  request<AssetTypeRead>(`/asset-types/${id}`, 'PATCH', data)

export const deactivateAssetType = (id: number) =>
  request<AssetTypeRead>(`/asset-types/${id}`, 'DELETE')
