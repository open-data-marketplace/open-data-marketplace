import { request } from './auth'
import type { AssetAttributeTypeCreate } from './generated/asset_attribute_type_create'
import type { AssetAttributeTypeUpdate } from './generated/asset_attribute_type_update'
import type { AssetAttributeTypeRead } from './generated/asset_attribute_type_read'
import type { AssetAttributeTypeListItem } from './generated/asset_attribute_type_list_item'
import type { AssetAttributeTypeAdminPageResponse } from './generated/asset_attribute_type_admin_page_response'
import type { AssetAttributeTypeOptions } from './generated/asset_attribute_type_options'

export type AttributeDefinition = AssetAttributeTypeListItem
export type AttributeDataType = AssetAttributeTypeCreate['data_type']
export type { AssetAttributeTypeCreate, AssetAttributeTypeUpdate }

export function listAttributeDefinitions(
  options: {
    search?: string
    dataType?: string
    active?: boolean
    assetTypeId?: number
    offset?: number
    limit?: number
  } = {},
): Promise<AssetAttributeTypeAdminPageResponse> {
  const params = new URLSearchParams({ include_inactive: 'true' })
  if (options.search) params.set('search', options.search)
  if (options.dataType) params.set('data_type', options.dataType)
  if (options.active !== undefined) params.set('active', String(options.active))
  if (options.assetTypeId !== undefined) params.set('asset_type_id', String(options.assetTypeId))
  if (options.offset !== undefined) params.set('offset', String(options.offset))
  if (options.limit !== undefined) params.set('limit', String(options.limit))
  return request<AssetAttributeTypeAdminPageResponse>(`/asset-attribute-types?${params}`, 'GET')
}

export const getAttributeTypeOptions = () =>
  request<AssetAttributeTypeOptions>('/asset-attribute-types/options', 'GET')
export const createAttributeDefinition = (assetTypeId: number, data: AssetAttributeTypeCreate) =>
  request<AssetAttributeTypeRead>(`/asset-types/${assetTypeId}/attribute-types`, 'POST', data)
export const updateAttributeDefinition = (id: number, data: AssetAttributeTypeUpdate) =>
  request<AssetAttributeTypeRead>(`/asset-attribute-types/${id}`, 'PATCH', data)
export const deactivateAttributeDefinition = (id: number) =>
  request<AssetAttributeTypeRead>(`/asset-attribute-types/${id}`, 'DELETE')

export function attributeDataTypeLabel(value: string) {
  return value === 'json' ? 'JSON' : value.charAt(0).toUpperCase() + value.slice(1)
}
