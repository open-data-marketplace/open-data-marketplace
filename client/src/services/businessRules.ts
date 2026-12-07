import { request } from './auth'
import type { BusinessRulePage } from './generated/business_rule_page'
import type { BusinessRuleFilters } from './generated/business_rule_filters'
import type { CheckBusinessRuleChange } from './generated/check_business_rule_change'
import type { CheckBusinessRulePage } from './generated/check_business_rule_page'
import type { BusinessRuleVersionPage } from './generated/business_rule_version_page'
export type { BusinessRuleVersionPage }

export function getBusinessRuleVersions(id: number, offset = 0) {
  // History pages preserve exact immutable version identities for readers and bookmarks.
  return request<BusinessRuleVersionPage>(
    `/business-rules/${id}/versions?offset=${offset}&limit=25`,
    'GET',
  )
}
export type { CheckBusinessRuleItem } from './generated/check_business_rule_item'
export type { CheckBusinessRulePage }

export function getCheckBusinessRules(checkId: number, offset = 0) {
  // The check modal shows only the latest mappings, with bounded navigation for larger sets.
  return request<CheckBusinessRulePage>(`/business-rules/checks/${checkId}?offset=${offset}`, 'GET')
}

export function getCheckBusinessRuleChoices(
  checkId: number,
  search: string,
  domainId: number | null,
  offset: number,
  signal?: AbortSignal,
) {
  // The server limits choices to unlinked Rules in Domains this person can manage.
  const params = new URLSearchParams({ search, offset: String(offset) })
  if (domainId !== null) params.set('data_domain_id', String(domainId))
  return request<CheckBusinessRulePage>(
    `/business-rules/checks/${checkId}/choices?${params}`,
    'GET',
    undefined,
    undefined,
    signal,
  )
}

export function changeCheckBusinessRule(checkId: number, data: CheckBusinessRuleChange) {
  // Adding, replacing and unlinking share one atomic, version-aware server command.
  return request<CheckBusinessRulePage>(`/business-rules/checks/${checkId}`, 'POST', data)
}

export type { BusinessRulePage } from './generated/business_rule_page'
export type { BusinessRuleListItem } from './generated/business_rule_list_item'
export type { BusinessRuleFilters } from './generated/business_rule_filters'

export function listBusinessRules(options: BusinessRuleFilters = {}): Promise<BusinessRulePage> {
  const params = new URLSearchParams()
  for (const [key, value] of Object.entries(options)) {
    if (Array.isArray(value)) {
      // Repeated IDs express an OR scope without flattening them into an invalid comma-separated ID.
      for (const id of value) params.append(key, String(id))
    } else if (value !== null && value !== undefined && value !== '') params.set(key, String(value))
  }
  return request<BusinessRulePage>(`/business-rules?${params}`, 'GET')
}

import type { BusinessRuleCreate } from './generated/business_rule_create'
import type { BusinessRuleVersionCreate } from './generated/business_rule_version_create'
import type { BusinessRuleDetail } from './generated/business_rule_detail'
import type { BusinessRuleLookupPage } from './generated/business_rule_lookup_page'
import type { UserDomainReference } from './generated/user_domain_reference'
export type {
  BusinessRuleCreate,
  BusinessRuleVersionCreate,
  BusinessRuleDetail,
  UserDomainReference,
}
export type { BusinessRuleLookupItem } from './generated/business_rule_lookup_item'
export type RuleLinkKind = 'entities' | 'attributes' | 'checks'

// Editor choices use current management authority, independently of overview discovery.
export const listRuleManagementDomains = () =>
  request<UserDomainReference[]>('/business-rules/management-domains', 'GET')
export const getBusinessRule = (id: number) =>
  request<BusinessRuleDetail>(`/business-rules/${id}`, 'GET')
export const createBusinessRule = (data: BusinessRuleCreate) =>
  request<BusinessRuleDetail>('/business-rules', 'POST', data)
export const createBusinessRuleVersion = (id: number, data: BusinessRuleVersionCreate) =>
  request<BusinessRuleDetail>(`/business-rules/${id}/versions`, 'POST', data)
export const deleteBusinessRule = (id: number) => request<void>(`/business-rules/${id}`, 'DELETE')

export function lookupRuleLinks(
  kind: RuleLinkKind,
  search: string,
  offset: number,
  signal?: AbortSignal,
) {
  // Keep selection searches bounded and cancel requests when the dialog closes.
  const params = new URLSearchParams({ search, offset: String(offset), limit: '25' })
  return request<BusinessRuleLookupPage>(
    `/business-rules/lookups/${kind}?${params}`,
    'GET',
    undefined,
    undefined,
    signal,
  )
}
