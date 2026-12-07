import { request } from './auth'
import type { Glossary } from './generated/glossary'
import type { GlossaryWrite } from './generated/glossary_write'
import type { RelationshipTargetGlossaryResponse } from './generated/relationship_target_glossary_response'

export type { Glossary } from './generated/glossary'

export type { RelationshipTargetGlossaryResponse as RelationshipTargetGlossary } from './generated/relationship_target_glossary_response'

export const deleteGlossary = (id: number) => request<void>(`/glossaries/${id}`, 'DELETE')

export const getGlossary = (id: number, signal?: AbortSignal) =>
  request<Glossary>(`/glossaries/${id}`, 'GET', undefined, undefined, signal)

export async function getGlossaryTermCount(
  id: number,
  collectionContext?: boolean,
): Promise<number> {
  const kinds = collectionContext
    ? '&kinds=business_object&kinds=business_attribute'
    : '&kinds=business_term'
  const page = await request<{ total: number }>(
    `/glossaries/${id}/terms?offset=0&limit=1${kinds}`,
    'GET',
  )
  return page.total
}

// Write contracts retain the API's optional visibility and parent defaults.
export const createGlossary = (data: GlossaryWrite) =>
  request<Glossary>('/glossaries', 'POST', data)

export const updateGlossary = (id: number, data: GlossaryWrite) =>
  request<Glossary>(`/glossaries/${id}`, 'PUT', data)

export const searchRelationshipTargetGlossaries = (
  sourceGlossaryId: number,
  query: string,
  excludeIds: number[],
  signal?: AbortSignal,
) => {
  const params = new URLSearchParams({
    source_glossary_id: String(sourceGlossaryId),
    q: query.trim(),
    limit: '25',
  })
  for (const glossaryId of excludeIds) params.append('exclude_ids', String(glossaryId))
  return request<RelationshipTargetGlossaryResponse[]>(
    `/glossaries/relationship-targets?${params}`,
    'GET',
    undefined,
    undefined,
    signal,
  )
}

export async function listGlossaries(
  scope?: 'terms' | 'collections' | 'collection_management',
): Promise<Glossary[]> {
  const glossaries: Glossary[] = []
  const pageSize = 100
  for (let offset = 0; ; offset += pageSize) {
    const page = await request<Glossary[]>(
      `/glossaries?offset=${offset}&limit=${pageSize}${scope ? `&scope=${scope}` : ''}`,
      'GET',
    )
    glossaries.push(...page)
    if (page.length < pageSize) return glossaries
  }
}
