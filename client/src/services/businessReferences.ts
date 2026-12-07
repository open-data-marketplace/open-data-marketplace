import { request } from './auth'
import type { BusinessTerm } from './businessTerms'
import type { BusinessConceptImport } from './generated/business_concept_import'
import type { BusinessReferenceAvailability } from './generated/business_reference_availability'
import type { BusinessReferenceTargets } from './generated/business_reference_targets'
import type { CollectionReferenceImport } from './generated/collection_reference_import'
import type { CollectionReferenceImportResult } from './generated/collection_reference_import_result'

export type { BusinessReferenceTarget } from './generated/business_reference_target'
export type { CollectionReferenceImportResult } from './generated/collection_reference_import_result'

export const getReferenceAvailability = (id: number) =>
  request<BusinessReferenceAvailability>(`/business-terms/${id}/reference-availability`, 'GET')

export const getReferenceTargets = (
  id: number,
  search: string,
  offset: number,
  signal?: AbortSignal,
) => {
  const query = new URLSearchParams({ search, offset: String(offset), limit: '7' })
  return request<BusinessReferenceTargets>(
    `/business-terms/${id}/reference-targets?${query}`,
    'GET',
    undefined,
    undefined,
    signal,
  )
}

export const createBusinessReference = (sourceId: number, targetId: number) =>
  request<BusinessTerm>(`/glossaries/${targetId}/business-references`, 'POST', {
    referenced_business_concept_id: sourceId,
  } satisfies BusinessConceptImport)

export const getCollectionReferenceTargets = (
  id: number,
  search: string,
  offset: number,
  signal?: AbortSignal,
) => {
  // The server selects destinations for the entire Collection, not the current catalogue page.
  const query = new URLSearchParams({ search, offset: String(offset), limit: '7' })
  return request<BusinessReferenceTargets>(
    `/glossaries/${id}/reference-targets?${query}`,
    'GET',
    undefined,
    undefined,
    signal,
  )
}

export const importCollectionReferences = (sourceId: number, targetId: number) =>
  request<CollectionReferenceImportResult>(
    `/glossaries/${targetId}/business-references/import-collection`,
    'POST',
    { source_collection_id: sourceId } satisfies CollectionReferenceImport,
  )

// Existing dependency protection decides whether this local identity can be removed.
export const removeBusinessReference = (term: BusinessTerm) =>
  request<void>(`/business-terms/${term.id}/reference`, 'DELETE', undefined, {
    'If-Match': `"${term.row_version}"`,
  })
