import { request } from './auth'
import type { AssetRelationshipTypeCreate } from './generated/asset_relationship_type_create'
import type { AssetRelationshipTypeUpdate } from './generated/asset_relationship_type_update'
import type { AssetRelationshipTypeRead } from './generated/asset_relationship_type_read'
import type { AssetRelationshipTypePage } from './generated/asset_relationship_type_page'
import type { AssetRelationshipTypeConstraintInput } from './generated/asset_relationship_type_constraint_input'

export type AssetRelationshipType = AssetRelationshipTypeRead
export type AssetTypeCombination = AssetRelationshipTypeConstraintInput
export type { AssetRelationshipTypeCreate, AssetRelationshipTypeUpdate }

export function listAssetRelationshipTypes(
  options: {
    search?: string
    active?: boolean
    offset?: number
    limit?: number
  } = {},
): Promise<AssetRelationshipTypePage> {
  const params = new URLSearchParams({ include_inactive: 'true' })
  if (options.search) params.set('search', options.search)
  if (options.active !== undefined) params.set('active', String(options.active))
  if (options.offset !== undefined) params.set('offset', String(options.offset))
  if (options.limit !== undefined) params.set('limit', String(options.limit))
  return request<AssetRelationshipTypePage>(`/asset-relationship-types?${params}`, 'GET')
}

export const createAssetRelationshipType = (data: AssetRelationshipTypeCreate) =>
  request<AssetRelationshipType>('/asset-relationship-types', 'POST', data)
export const updateAssetRelationshipType = (id: number, data: AssetRelationshipTypeUpdate) =>
  request<AssetRelationshipType>(`/asset-relationship-types/${id}`, 'PATCH', data)
export const deactivateAssetRelationshipType = (id: number) =>
  request<AssetRelationshipType>(`/asset-relationship-types/${id}`, 'DELETE')

export async function findAssetRelationshipType(code: string) {
  // Inspect the real metamodel identity without assuming its ID or catalogue page.
  for (let offset = 0; ; offset += 100) {
    const page = await listAssetRelationshipTypes({
      search: code,
      active: true,
      offset,
      limit: 100,
    })
    const found = page.items.find((type) => type.code === code)
    if (found) return found
    if (!page.items.length || offset + page.items.length >= page.total) return undefined
  }
}

// Load every definition so overview filters and connections cover the full metamodel.
export async function listAllAssetRelationshipTypes(): Promise<AssetRelationshipType[]> {
  const items: AssetRelationshipType[] = []
  for (;;) {
    const page = await listAssetRelationshipTypes({ offset: items.length, limit: 100 })
    items.push(...page.items)
    if (items.length >= page.total) return items
    if (!page.items.length)
      throw new Error('Relationship Types changed while loading. Retry loading the overview.')
  }
}
