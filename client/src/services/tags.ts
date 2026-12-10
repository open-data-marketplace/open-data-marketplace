import { anonymousVisitor } from './accessState'
import { request } from './auth'
import type { TagResponse } from './generated/tag_response'
import type { TagOverviewPage } from './generated/tag_overview_page'
import type { TagOverviewQuery } from './generated/tag_overview_query'
import type { TagPage } from './generated/tag_page'
import type { TagCreate } from './generated/tag_create'
import type { TagPatch } from './generated/tag_patch'
import type { TagEntityType } from './generated/tag_entity_type'
import type { TagPermissions } from './generated/tag_permissions'
import type { TagAssignmentsUpdate } from './generated/tag_assignments_update'

export type Tag = TagResponse
export type EntityType = TagEntityType
export type { TagPermissions, TagCreate, TagPatch }
export const entityLabels: Record<EntityType, string> = {
  business_term: 'Business term',
  glossary: 'Glossary',
  use_case: 'Use case',
  data_product: 'Data product',
  data_asset: 'Data asset',
  critical_data_element: 'Critical data element',
}

export function listTags(
  options: { search?: string; isActive?: boolean; offset?: number; limit?: number } = {},
  signal?: AbortSignal,
): Promise<TagPage> {
  // Search the one global catalogue; assignments never create definitions.
  const params = new URLSearchParams({
    offset: String(options.offset ?? 0),
    limit: String(options.limit ?? 10),
  })
  if (options.search) params.set('search', options.search)
  if (options.isActive !== undefined) params.set('is_active', String(options.isActive))
  return request(`/tags?${params}`, 'GET', undefined, undefined, signal)
}

export function listTagOverview(
  options: Required<TagOverviewQuery>,
  signal?: AbortSignal,
): Promise<TagOverviewPage> {
  // The catalogue sorts and searches across the full authorised tag population.
  const params = new URLSearchParams({
    search: options.search,
    sort: options.sort,
    offset: String(options.offset),
    limit: String(options.limit),
  })
  return request(`/tags/overview?${params}`, 'GET', undefined, undefined, signal)
}

export function entityTagsPath(type: EntityType, id: number): string {
  // Keep all registered entity kinds on the same shared assignment API.
  return `/tags/entities/${type}/${id}`
}

export async function getEntityTags(
  type: EntityType,
  id: number,
  signal?: AbortSignal,
): Promise<Tag[]> {
  // Load every existing assignment so an edit never silently drops tags beyond the first page.
  const items: Tag[] = []
  for (let offset = 0; ; offset += 100) {
    const page = await request<TagPage>(
      `${entityTagsPath(type, id)}?offset=${offset}&limit=100`,
      'GET',
      undefined,
      undefined,
      signal,
    )
    items.push(...page.items)
    if (!page.items.length || items.length >= page.total) return items
  }
}

export function getTagPermissions(
  type: EntityType,
  id: number,
  signal?: AbortSignal,
): Promise<TagPermissions> {
  if (anonymousVisitor.value) return Promise.resolve({ can_assign: false, contexts: [] })
  // Tag-specific backend decisions include inherited custody and exact Data Domain stewardship.
  return request(`${entityTagsPath(type, id)}/permissions`, 'GET', undefined, undefined, signal)
}

export function saveEntityTags(
  type: EntityType,
  id: number,
  tagIds: number[],
  expectedIds: number[],
): Promise<TagPage> {
  // One transaction preserves the previous selection if any change fails or the baseline is stale.
  const body: TagAssignmentsUpdate = { tag_ids: tagIds, expected_tag_ids: expectedIds }
  return request(entityTagsPath(type, id), 'PATCH', body)
}

export function createTag(data: TagCreate): Promise<Tag> {
  // Only backend-authorized administrators can change the global vocabulary.
  return request('/tags', 'POST', data)
}
export function updateTag(id: number, data: TagPatch): Promise<Tag> {
  // Renaming keeps the stable slug; deactivation preserves assignments.
  return request(`/tags/${id}`, 'PATCH', data)
}
export function deleteTag(id: number): Promise<void> {
  // Deletion removes this shared definition and all its assignments after explicit confirmation.
  return request(`/tags/${id}`, 'DELETE')
}
export function slugFromName(name: string): string {
  // Provide the required machine identifier while keeping the administration form business-focused.
  return (
    name
      .normalize('NFKD')
      .replace(/[\u0300-\u036f]/g, '')
      .toLowerCase()
      .replace(/[^a-z0-9]+/g, '-')
      .replace(/^-|-$/g, '')
      .slice(0, 120)
      .replace(/-$/, '') || `tag-${crypto.randomUUID()}`
  )
}

export function getTag(id: number, signal?: AbortSignal): Promise<Tag> {
  // Stable IDs survive global definition renames and include inactive historical labels.
  return request(`/tags/${id}`, 'GET', undefined, undefined, signal)
}
