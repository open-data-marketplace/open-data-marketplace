import { request } from './auth'
import type { BusinessTerm } from './generated/business_term'
import type { BusinessTermCreate } from './generated/business_term_create'
import type { BusinessTermSearchResult } from './generated/business_term_search_result'
import type { WorkingRevisionWrite } from './generated/working_revision_write'
import type { DefinitionSuggestionRequest } from './generated/definition_suggestion_request'
import type { DefinitionSuggestionResponse } from './generated/definition_suggestion_response'
import type { AiBusinessTermSuggestionsResponse } from './generated/ai_business_term_suggestions_response'
import type { AiBusinessTermsRequest } from './generated/ai_business_terms_request'
import type { BulkBusinessTermsRequest } from './generated/bulk_business_terms_request'
import type { RevisionComparisonResponse } from './generated/revision_comparison_response'
import type { BusinessReferenceDefinitionUpdate } from './generated/business_reference_definition_update'
import type { TermRevisionSummary } from './generated/term_revision_summary'
import type { TermRevision } from './generated/term_revision'

export type { BusinessTerm } from './generated/business_term'
export type { AiBusinessTermSuggestion } from './generated/ai_business_term_suggestion'
export type { RevisionComparisonResponse } from './generated/revision_comparison_response'
export type { TermRevisionSummary } from './generated/term_revision_summary'
export type { TermRevision } from './generated/term_revision'

export interface TermProperty {
  name: string
  value: string
}

export type BusinessTermKind = NonNullable<BusinessTerm['kind']>

// The term's row_version is its optimistic-lock token (sent as the If-Match ETag).
const ifMatch = (term: Pick<BusinessTerm, 'row_version'>) => ({
  'If-Match': `"${term.row_version}"`,
})

export const createBusinessTerm = (data: BusinessTermCreate) =>
  request<BusinessTerm>('/business-terms', 'POST', data)

// Suggest only a definition; the author still saves the Business term explicitly.
export const suggestBusinessTermDefinition = (
  data: DefinitionSuggestionRequest,
  signal?: AbortSignal,
) =>
  request<DefinitionSuggestionResponse>(
    '/business-terms/suggest-definition',
    'POST',
    data,
    undefined,
    signal,
  )

export const suggestGlossaryBusinessTerms = (
  glossaryId: number,
  sourceText: string,
  signal?: AbortSignal,
  scope: AiBusinessTermsRequest['scope'] = 'glossary',
) =>
  request<AiBusinessTermSuggestionsResponse>(
    `/glossaries/${glossaryId}/business-terms/ai-suggestions`,
    'POST',
    {
      source_text: sourceText,
      ...(scope === 'business_layer' ? { scope } : {}),
    } satisfies AiBusinessTermsRequest,
    undefined,
    signal,
  )

export const createGlossaryBusinessTerms = (glossaryId: number, data: BulkBusinessTermsRequest) =>
  request<BusinessTerm[]>(`/glossaries/${glossaryId}/business-terms/bulk`, 'POST', data)

export const getPublishedRevision = (id: number) =>
  request<TermRevision>(`/business-terms/${id}/published`, 'GET')

export const getWorkingRevision = (id: number) =>
  request<TermRevision>(`/business-terms/${id}/working`, 'GET')

// Edits, publication and discards add or change revisions, so cached
// revision comparisons for the term are refreshed afterwards.
const refreshingComparisons = (id: number) => (updated: BusinessTerm) => {
  invalidateTermRevisionComparisons(id)
  return updated
}

export const saveWorkingRevision = (term: BusinessTerm, data: WorkingRevisionWrite) =>
  request<BusinessTerm>(`/business-terms/${term.id}/working`, 'PUT', data, ifMatch(term)).then(
    refreshingComparisons(term.id),
  )

export const publishWorkingRevision = (term: BusinessTerm, revisionId: number) =>
  request<BusinessTerm>(
    `/business-terms/${term.id}/working/publish`,
    'POST',
    { revision_id: revisionId },
    ifMatch(term),
  ).then(refreshingComparisons(term.id))

export const discardWorkingRevision = (term: BusinessTerm) =>
  request<BusinessTerm>(
    `/business-terms/${term.id}/working`,
    'DELETE',
    undefined,
    ifMatch(term),
  ).then(refreshingComparisons(term.id))

export const archiveBusinessTerm = (term: BusinessTerm) =>
  request<BusinessTerm>(`/business-terms/${term.id}/archive`, 'POST', {}, ifMatch(term))

export const restoreBusinessTerm = (term: BusinessTerm) =>
  request<BusinessTerm>(`/business-terms/${term.id}/restore`, 'POST', {}, ifMatch(term))

export const listTermRevisions = (id: number) =>
  request<TermRevisionSummary[]>(`/business-terms/${id}/revisions`, 'GET')

// Revision comparisons are cached per Business Term and revision so hovering
// back and forth over the history does not refetch the same snapshot pair.
const revisionComparisons = new Map<string, Promise<RevisionComparisonResponse>>()

export function getTermRevisionComparison(
  id: number,
  revisionId: number,
): Promise<RevisionComparisonResponse> {
  const key = `${id}:${revisionId}`
  const cached = revisionComparisons.get(key)
  if (cached) return cached
  const pending = request<RevisionComparisonResponse>(
    `/business-terms/${id}/revisions/${revisionId}/comparison`,
    'GET',
  )
  revisionComparisons.set(key, pending)
  // Failed comparisons are forgotten so Retry asks the server again.
  pending.catch(() => {
    if (revisionComparisons.get(key) === pending) revisionComparisons.delete(key)
  })
  return pending
}

// Edits and publication change the revision sequence, so a term's cached
// comparisons are dropped whenever its history may have moved on.
export function invalidateTermRevisionComparisons(id: number): void {
  for (const key of revisionComparisons.keys()) {
    if (key.startsWith(`${id}:`)) revisionComparisons.delete(key)
  }
}

export const getBusinessTerm = (id: number, signal?: AbortSignal) =>
  request<BusinessTerm>(`/business-terms/${id}`, 'GET', undefined, undefined, signal)

// A virtual reference saves only its Collection-local definition, never source content.
export const updateReferenceDefinition = (
  term: BusinessTerm,
  data: BusinessReferenceDefinitionUpdate,
) => request<BusinessTerm>(`/business-terms/${term.id}/reference`, 'PATCH', data, ifMatch(term))

export const searchBusinessTermParents = (
  glossaryId: number,
  query: string,
  excludeId?: number,
  signal?: AbortSignal,
) => {
  const params = new URLSearchParams({
    glossary_id: String(glossaryId),
    q: query.trim(),
    archived: 'false',
    compact: 'true',
    offset: '0',
    limit: '20',
  })
  if (excludeId !== undefined) params.set('exclude_id', String(excludeId))
  return request<BusinessTermSearchResult[]>(
    `/business-terms?${params}`,
    'GET',
    undefined,
    undefined,
    signal,
  )
}

export async function listCollectionMembers(
  glossaryId: number,
  options: {
    search: string
    statuses: string[]
    kinds: string[]
    origins: string[]
    usedIn?: string[]
    ownerId: number | null
    letter: string | null
    sort: string
    offset: number
    limit: number
  },
  signal?: AbortSignal,
) {
  const query = new URLSearchParams({
    glossary_id: String(glossaryId),
    paged: 'true',
    q: options.search,
    sort: options.sort,
    offset: String(options.offset),
    limit: String(options.limit),
  })
  for (const kind of options.kinds.length
    ? options.kinds
    : ['business_object', 'business_attribute'])
    query.append('kinds', kind)
  for (const origin of options.origins) query.append('origin', origin)
  for (const used of options.usedIn ?? []) query.append('used_in_other_collections', used)
  for (const status of options.statuses) query.append('statuses', status)
  if (options.ownerId !== null) query.set('owner_id', String(options.ownerId))
  if (options.letter) query.set('letter', options.letter)
  return request<import('./generated/business_term_page').BusinessTermPage>(
    `/business-terms?${query}`,
    'GET',
    undefined,
    undefined,
    signal,
  )
}

export async function listBusinessTermsForGlossary(
  glossaryId: number,
  signal?: AbortSignal,
): Promise<BusinessTerm[]> {
  const businessTerms: BusinessTerm[] = []
  const pageSize = 100
  for (let offset = 0; ; offset += pageSize) {
    signal?.throwIfAborted()
    const page = await request<BusinessTerm[]>(
      `/business-terms?glossary_id=${glossaryId}&offset=${offset}&limit=${pageSize}`,
      'GET',
      undefined,
      undefined,
      signal,
    )
    businessTerms.push(...page)
    if (page.length < pageSize) return businessTerms
  }
}

export async function listBusinessTerms(
  options: { tagIds?: number[]; kinds?: NonNullable<BusinessTerm['kind']>[] } = {},
  signal?: AbortSignal,
): Promise<BusinessTerm[]> {
  const businessTerms: BusinessTerm[] = []
  const pageSize = 100
  for (let offset = 0; ; offset += pageSize) {
    signal?.throwIfAborted()
    const params = new URLSearchParams({
      archived: 'false',
      offset: String(offset),
      limit: String(pageSize),
    })
    // Kind scopes only browsing; relationship selectors continue to include all catalogue kinds.
    for (const kind of options.kinds ?? []) params.append('kinds', kind)
    for (const tagId of options.tagIds ?? []) params.append('tag_ids', String(tagId))
    const page = await request<BusinessTerm[]>(
      `/business-terms?${params}`,
      'GET',
      undefined,
      undefined,
      signal,
    )
    businessTerms.push(...page)
    if (page.length < pageSize) return businessTerms
  }
}
