import { request } from './auth'
import type { DomainActivityPage } from './generated/domain_activity_page'
import type { Domain } from './generated/domain'
import type { DomainStewardAssignmentResponse as DomainStewardAssignment } from './generated/domain_steward_assignment_response'
import type { DomainStewardAssignmentCreate } from './generated/domain_steward_assignment_create'
import type { DomainStewardPersonResponse as DomainStewardPerson } from './generated/domain_steward_person_response'
import type { DomainStewardsResponse as DomainStewards } from './generated/domain_stewards_response'

export type { Domain } from './generated/domain'
export type { DomainStewardAssignmentResponse as DomainStewardAssignment } from './generated/domain_steward_assignment_response'
export type { DomainStewardAssignmentCreate } from './generated/domain_steward_assignment_create'
export type { DomainStewardPersonResponse as DomainStewardPerson } from './generated/domain_steward_person_response'
export type { DomainStewardsResponse as DomainStewards } from './generated/domain_stewards_response'

export const deleteDomain = (id: number) => request<void>(`/domains/${id}`, 'DELETE')
export const getDomain = (id: number) => request<Domain>(`/domains/${id}`, 'GET')
export const getDomainStewards = (id: number) =>
  request<DomainStewards>(`/domains/${id}/stewards`, 'GET')
export const searchDomainStewardCandidates = (id: number, search: string, signal?: AbortSignal) =>
  request<DomainStewardPerson[]>(
    `/domains/${id}/stewards/candidates?search=${encodeURIComponent(search)}`,
    'GET',
    undefined,
    undefined,
    signal,
  )
export const addDomainSteward = (id: number, data: DomainStewardAssignmentCreate) =>
  request<DomainStewardAssignment>(`/domains/${id}/stewards`, 'POST', data)
export const removeDomainSteward = (domainId: number, assignmentId: number) =>
  request<void>(`/domains/${domainId}/stewards/${assignmentId}`, 'DELETE')

export const createDomain = (data: Omit<Domain, 'id'>) => request<Domain>('/domains', 'POST', data)
export const updateDomain = (id: number, data: Omit<Domain, 'id'>) =>
  request<Domain>(`/domains/${id}`, 'PUT', data)

export const listDomains = (options: { rootOnly?: boolean; signal?: AbortSignal } = {}) =>
  listDomainPages('/domains', options.rootOnly, options.signal)
export const listManagedDomains = () => listDomainPages('/admin/domains')

async function listDomainPages(
  path: string,
  rootOnly = false,
  signal?: AbortSignal,
): Promise<Domain[]> {
  const domains: Domain[] = []
  const pageSize = 100
  for (let offset = 0; ; offset += pageSize) {
    const scope = rootOnly ? '&root_only=true' : ''
    const page = await request<Domain[]>(
      `${path}?offset=${offset}&limit=${pageSize}${scope}`,
      'GET',
      undefined,
      undefined,
      signal,
    )
    // A departed filter panel must never schedule the next page, even after a late success.
    signal?.throwIfAborted()
    domains.push(...page)
    if (page.length < pageSize) return domains
  }
}

// Request a bounded page of changes for the selected Data Domain.
export const listDomainActivity = (id: number, query: URLSearchParams, signal?: AbortSignal) =>
  request<DomainActivityPage>(
    `/domains/${id}/activity?${query}`,
    'GET',
    undefined,
    undefined,
    signal,
  )
