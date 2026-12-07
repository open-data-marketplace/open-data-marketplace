import { request } from './auth'
import type { ApplicationDomain as ApplicationDomainRecord } from './generated/application_domain'
import type { PublicApplicationDomainResponse } from './generated/public_application_domain_response'
import type { ApplicationDomainSourceSystemPage } from './generated/application_domain_source_system_page'
import type { ApplicationDomainWrite } from './generated/application_domain_write'
import type { ApplicationDomainPerson } from './generated/application_domain_person'
import type { ApplicationDomainCustodians } from './generated/application_domain_custodians'
import type { ApplicationDomainCustodianCreate } from './generated/application_domain_custodian_create'
import type { ApplicationDomainCustodianAssignment } from './generated/application_domain_custodian_assignment'

// Public reads add safe association totals; signed-in reads keep their existing contract.
export type ApplicationDomain = ApplicationDomainRecord &
  Partial<Pick<PublicApplicationDomainResponse, 'source_system_count'>>
export type { ApplicationDomainWrite } from './generated/application_domain_write'
export type { ApplicationDomainSourceSystemPage } from './generated/application_domain_source_system_page'

export function listApplicationDomainSourceSystems(id: number, offset = 0, limit = 20) {
  // Domain-scoped summaries are readable without granting access to source configuration.
  return request<ApplicationDomainSourceSystemPage>(
    `/application-domains/${id}/source-systems?offset=${offset}&limit=${limit}`,
    'GET',
  )
}

export function createApplicationDomain(data: ApplicationDomainWrite) {
  // Establish an application domain with an accountable person and optional parent.
  return request<ApplicationDomain>('/application-domains', 'POST', data)
}

export function updateApplicationDomain(id: number, data: ApplicationDomainWrite) {
  // Save metadata and hierarchy changes through the server's authorization rules.
  return request<ApplicationDomain>(`/application-domains/${id}`, 'PUT', data)
}

export function deleteApplicationDomain(id: number) {
  // The server removes the whole application-domain branch in one transaction.
  return request<void>(`/application-domains/${id}`, 'DELETE')
}

export async function listApplicationDomains(managed = false): Promise<ApplicationDomain[]> {
  // Read every bounded page so parent choices and the overview cover the complete hierarchy.
  const path = managed ? '/admin/application-domains' : '/application-domains'
  const domains: ApplicationDomain[] = []
  const pageSize = 100
  for (let offset = 0; ; offset += pageSize) {
    const page = await request<ApplicationDomain[]>(
      `${path}?offset=${offset}&limit=${pageSize}`,
      'GET',
    )
    domains.push(...page)
    if (page.length < pageSize) return domains
  }
}

export type { ApplicationDomainPerson } from './generated/application_domain_person'
export type { ApplicationDomainCustodians } from './generated/application_domain_custodians'
export type { ApplicationDomainCustodianAssignment } from './generated/application_domain_custodian_assignment'

export function getApplicationDomain(id: number) {
  // Resolve canonical metadata for the application-domain detail page.
  return request<ApplicationDomain>(`/application-domains/${id}`, 'GET')
}

export function getApplicationDomainCustodians(id: number) {
  // Contacts and management capabilities are resolved together by the server.
  return request<ApplicationDomainCustodians>(`/application-domains/${id}/custodians`, 'GET')
}

export function searchApplicationDomainCustodianCandidates(
  id: number,
  search: string,
  signal?: AbortSignal,
  role: NonNullable<ApplicationDomainCustodianCreate['role']> = 'data_custodian',
) {
  // Owners select from enabled people who are not already assigned to this exact domain.
  return request<ApplicationDomainPerson[]>(
    `/application-domains/${id}/custodians/candidates?${new URLSearchParams({ search, ...(role === 'data_engineer' ? { role } : {}) })}`,
    'GET',
    undefined,
    undefined,
    signal,
  )
}

export function addApplicationDomainCustodian(
  id: number,
  userId: number,
  role: NonNullable<ApplicationDomainCustodianCreate['role']> = 'data_custodian',
) {
  // Only technical responsibilities are assigned here; ownership transfers use the domain editor.
  return request<ApplicationDomainCustodianAssignment>(
    `/application-domains/${id}/custodians`,
    'POST',
    { user_id: userId, ...(role === 'data_engineer' ? { role } : {}) },
  )
}

export function removeApplicationDomainCustodian(
  domainId: number,
  assignmentId: number,
  role: NonNullable<ApplicationDomainCustodianCreate['role']> = 'data_custodian',
) {
  // An assignment identity is always scoped to its application domain before removal.
  return request<void>(
    `/application-domains/${domainId}/custodians/${assignmentId}${role === 'data_engineer' ? '?role=data_engineer' : ''}`,
    'DELETE',
  )
}
