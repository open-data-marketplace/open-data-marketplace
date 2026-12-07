import { request } from './auth'
import type { PolicyInput } from './generated/policy_input'
import type { PolicyRead } from './generated/policy_read'
import type { PublishedSourceRules } from './generated/published_source_rules'
import type { ContainerPage } from './generated/container_page'
import type { ScopeCountsRead } from './generated/scope_counts_read'
import type { PreviewRead } from './generated/preview_read'
import type { AssetImpactPage } from './generated/asset_impact_page'
import type { SourceSystemSyncRunRead } from './generated/source_system_sync_run_read'

export type DraftPolicy = Required<Omit<PolicyInput, 'catalog_review_enabled'>> &
  Pick<PolicyInput, 'catalog_review_enabled'>
export type { PolicyRead, ContainerPage, PreviewRead }
export const policyPath = (source: number, policy: number) =>
  `/source-systems/${source}/scan-policies/${policy}`

export function editablePolicy(policy?: PolicyRead): DraftPolicy {
  // Strip read-only rule identities before sending an atomic draft replacement.
  const target = (rule: Omit<NonNullable<PolicyInput['scope_rules']>[number], 'action'>) => ({
    name: rule.name,
    kind: rule.kind,
    match: rule.match,
    pattern: rule.pattern,
    parent_identity: rule.parent_identity,
    enabled: rule.enabled,
    logical_key: rule.logical_key,
  })
  return {
    catalog_review_enabled: policy?.catalog_review_enabled ?? false,
    default_scan_action: policy?.default_scan_action ?? 'include',
    unmatched_domain_action: policy?.unmatched_domain_action ?? 'source_default',
    scope_rules:
      policy?.scope_rules.map((rule) => ({ ...target(rule), action: rule.action })) ?? [],
    domain_rules:
      policy?.domain_rules.map((rule) => ({
        ...target(rule),
        action: rule.action,
        domain_id: rule.domain_id,
      })) ?? [],
  }
}
// Every decision, preview and rule match is returned by the same evaluator as the worker.
export const listPolicies = (source: number) =>
  request<PolicyRead[]>(`/source-systems/${source}/scan-policies`, 'GET')
// Rule names do not establish team ownership; the server resolves delegated boundaries.
export const publishedSourceRules = (source: number) =>
  request<PublishedSourceRules>(`/source-systems/${source}/published-rules`, 'GET')
export const createPolicy = (source: number, draft: PolicyInput) =>
  request<PolicyRead>(`/source-systems/${source}/scan-policies`, 'POST', draft)
export const savePolicy = (source: number, policy: PolicyRead, draft: PolicyInput) =>
  request<PolicyRead>(policyPath(source, policy.id), 'PUT', { ...draft, revision: policy.revision })
export function containerDecisions(
  source: number,
  policy: number,
  options: {
    kind?: 'catalog' | 'database' | 'schema'
    offset?: number
    limit?: number
    search?: string
    status?: string
    parent_id?: number
    unimported?: boolean
    eligible?: boolean
  } = {},
  signal?: AbortSignal,
) {
  // Filtering happens before server pagination so counts and bulk scope remain honest.
  const params = new URLSearchParams(
    Object.entries(options)
      .filter(([, value]) => value !== undefined && value !== '')
      .map(([key, value]) => [key, String(value)]),
  )
  return request<ContainerPage>(
    `${policyPath(source, policy)}/containers?${params}`,
    'GET',
    undefined,
    undefined,
    signal,
  )
}
export const previewPolicy = (source: number, policy: number) =>
  request<PreviewRead>(`${policyPath(source, policy)}/preview`, 'POST')
// Live overview counts are read-only and bound to the current policy review token.
export const liveScopeCounts = (
  source: number,
  policy: number,
  token: string,
  signal?: AbortSignal,
) =>
  request<ScopeCountsRead>(
    `${policyPath(source, policy)}/scope-counts`,
    'POST',
    { preview_token: token },
    undefined,
    signal,
  )
export const publishPolicy = (source: number, policy: number, token: string, scan: boolean) =>
  request<PolicyRead>(`${policyPath(source, policy)}/publish`, 'POST', {
    preview_token: token,
    launch_scan: scan,
  })
// Unity setup inventories catalog pages synchronously and never queues child metadata scanning.
export const discoverCatalogs = (source: number, signal?: AbortSignal) =>
  request<SourceSystemSyncRunRead>(
    `/source-systems/${source}/catalog-discovery`,
    'POST',
    undefined,
    undefined,
    signal,
  )
export const discoverContainers = (source: number) =>
  request<SourceSystemSyncRunRead>(`/source-systems/${source}/discovery-jobs`, 'POST')
export const policyImpacts = (
  source: number,
  policy: number,
  category: 'domain_changes' | 'leaving_scope' | 'ownership_exceptions',
  offset = 0,
) =>
  request<AssetImpactPage>(
    `${policyPath(source, policy)}/impacts?category=${category}&offset=${offset}&limit=10`,
    'GET',
  )
export const testPolicyRule = (
  source: number,
  policy: number,
  category: 'scope' | 'domain',
  index: number,
) =>
  request<ContainerPage>(
    `${policyPath(source, policy)}/rule-matches?category=${category}&index=${index}`,
    'GET',
  )

// Only an unchanged draft can be discarded; historical published policies stay immutable.
export const discardPolicy = (source: number, policy: PolicyRead) =>
  request<void>(`${policyPath(source, policy.id)}?revision=${policy.revision}`, 'DELETE')
