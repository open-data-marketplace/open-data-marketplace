import { shallowRef } from 'vue'
import { request } from './auth'
import type { BusinessTerm } from './generated/business_term'
import type { RelationshipPage } from './generated/relationship_page'
import type { RelationshipResponse } from './generated/relationship_response'
import type { RelationshipType } from './generated/relationship_type'
import type { RelationshipTypeCreate } from './generated/relationship_type_create'
import type { RelationshipCreate } from './generated/relationship_create'
import type { RelationshipUpdate } from './generated/relationship_update'
import type { RelationshipTypeUpdate } from './generated/relationship_type_update'
import type { StarterRelationshipResponse } from './generated/starter_relationship_response'

export type { RelationshipPage } from './generated/relationship_page'
export type { RelationshipResponse as TermRelationship } from './generated/relationship_response'
export type { RelationshipType } from './generated/relationship_type'

// Mounted pickers hold local lists; a successful kit invalidates this glossary only.
export const relationshipTypeVersions = shallowRef<Record<number, number>>({})

export const getStarterRelationshipTypes = (glossaryId: number) =>
  request<RelationshipTypeCreate[]>(
    `/glossaries/${glossaryId}/relationship-types/starter-kit`,
    'GET',
  )

export async function addStarterRelationshipTypes(glossaryId: number) {
  const result = await request<StarterRelationshipResponse>(
    `/glossaries/${glossaryId}/relationship-types/starter-kit`,
    'POST',
  )
  relationshipTypeVersions.value = {
    ...relationshipTypeVersions.value,
    [glossaryId]: (relationshipTypeVersions.value[glossaryId] ?? 0) + 1,
  }
  return result
}

export type RelationshipDirection = 'outgoing' | 'incoming' | 'both'
export type RelationshipState = RelationshipResponse['state']

// The API owns assertion fields and optional relationship-policy defaults.
export type RelationshipWrite = RelationshipCreate
export type RelationshipTypeWrite = RelationshipTypeUpdate

export interface RelationshipFilters {
  direction: RelationshipDirection
  state: RelationshipState | ''
  relationshipTypeId: number | null
  subject: string
  target: string
  offset: number
  limit: number
}

// Row versions are the optimistic-lock tokens, sent as If-Match ETags.
const ifMatch = (entity: { row_version: number }) => ({ 'If-Match': `"${entity.row_version}"` })

export const listTermRelationships = (termId: number, includeRetired: boolean) =>
  request<RelationshipResponse[]>(
    `/business-terms/${termId}/relationships?direction=both&limit=200&include_retired=${includeRetired}`,
    'GET',
  )

export const createRelationship = (termId: number, data: RelationshipWrite) =>
  request<RelationshipResponse>(`/business-terms/${termId}/relationships`, 'POST', data)

export const updateRelationship = (
  termId: number,
  relationship: RelationshipResponse,
  data: RelationshipUpdate,
) =>
  request<RelationshipResponse>(
    `/business-terms/${termId}/relationships/${relationship.id}`,
    'PUT',
    data,
    ifMatch(relationship),
  )

export const removeDraftRelationship = (termId: number, relationship: RelationshipResponse) =>
  request<void>(
    `/business-terms/${termId}/relationships/${relationship.id}`,
    'DELETE',
    undefined,
    ifMatch(relationship),
  )

export const requestRelationshipRetirement = (termId: number, relationship: RelationshipResponse) =>
  request<RelationshipResponse>(
    `/business-terms/${termId}/relationships/${relationship.id}/retire`,
    'POST',
    {},
    ifMatch(relationship),
  )

export const cancelRelationshipRetirement = (termId: number, relationship: RelationshipResponse) =>
  request<RelationshipResponse>(
    `/business-terms/${termId}/relationships/${relationship.id}/restore`,
    'POST',
    {},
    ifMatch(relationship),
  )

export function listGlossaryRelationships(glossaryId: number, filters: RelationshipFilters) {
  const query = new URLSearchParams({
    direction: filters.direction,
    offset: String(filters.offset),
    limit: String(filters.limit),
  })
  if (filters.state) query.set('state', filters.state)
  if (filters.relationshipTypeId)
    query.set('relationship_type_id', String(filters.relationshipTypeId))
  if (filters.subject.trim()) query.set('subject', filters.subject.trim())
  if (filters.target.trim()) query.set('target', filters.target.trim())
  return request<RelationshipPage>(`/glossaries/${glossaryId}/relationships?${query}`, 'GET')
}

export const listRelationshipTypes = (glossaryId: number, includeRetired = false) =>
  request<RelationshipType[]>(
    `/glossaries/${glossaryId}/relationship-types?include_retired=${includeRetired}`,
    'GET',
  )

export const createRelationshipType = (
  glossaryId: number,
  data: RelationshipTypeWrite & { key: string },
) => request<RelationshipType>(`/glossaries/${glossaryId}/relationship-types`, 'POST', data)

export const updateRelationshipType = (type: RelationshipType, data: RelationshipTypeWrite) =>
  request<RelationshipType>(
    `/glossaries/${type.glossary_id}/relationship-types/${type.id}`,
    'PUT',
    data,
    ifMatch(type),
  )

export const setRelationshipTypeRetired = (type: RelationshipType, retired: boolean) =>
  request<RelationshipType>(
    `/glossaries/${type.glossary_id}/relationship-types/${type.id}/${retired ? 'retire' : 'restore'}`,
    'POST',
    {},
    ifMatch(type),
  )

export const searchTargetTerms = (
  query: string,
  sourceTermId: number,
  glossaryIds: number[],
  relationshipTypeId: number | null,
  signal?: AbortSignal,
) => {
  const params = new URLSearchParams({
    source_term_id: String(sourceTermId),
    q: query.trim(),
    archived: 'false',
    limit: '20',
  })
  for (const glossaryId of glossaryIds) {
    params.append('target_glossary_id', String(glossaryId))
  }
  if (relationshipTypeId !== null) params.set('relationship_type_id', String(relationshipTypeId))
  return request<BusinessTerm[]>(
    `/business-terms/relationship-targets?${params}`,
    'GET',
    undefined,
    undefined,
    signal,
  )
}

// Reads exactly like a sentence: "Customer — owns → Account".
export const describeAssertion = (subject: string, predicate: string, object: string) =>
  `${subject} — ${predicate} → ${object}`
