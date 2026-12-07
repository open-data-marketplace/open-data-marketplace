import type { GroupSaveInput } from './generated/group_save_input'
import type { FilterGroupPolicyInput } from './generated/filter_group_policy_input'
import type { FilterPreviewInput } from './generated/filter_preview_input'
import type { FilterPreviewRead } from './generated/filter_preview_read'
export type GroupDraft = Required<Omit<FilterGroupPolicyInput, 'catalog_review_enabled'>> &
  Pick<FilterGroupPolicyInput, 'catalog_review_enabled'>
import { request } from './auth'
import type { GroupWorkspace } from './generated/group_workspace'
import type { GroupRead } from './generated/group_read'
import type { GroupInput } from './generated/group_input'
import type { GroupUpdate } from './generated/group_update'
import type { FilterGroupPolicyRead } from './generated/filter_group_policy_read'
import type { FilterGroupPage } from './generated/filter_group_page'
import type { GroupMemberOptions } from './generated/group_member_options'
import type { GroupMembersInput } from './generated/group_members_input'
import type { GroupActivity } from './generated/group_activity'
export type ActivityCategory = 'all' | NonNullable<GroupActivity['category']>
import type { GroupPreview } from './generated/group_preview'
import type { AssetImpactPage } from './generated/asset_impact_page'
import type { GroupRunRead } from './generated/group_run_read'

export type { GroupRead, FilterGroupPolicyRead, FilterGroupPage, GroupPreview }
export const groupBase = (source: number) => `/source-systems/${source}/filter-groups`
export const groupPath = (source: number, group: number) => `${groupBase(source)}/${group}`
// Request contracts are generated from OpenAPI; authorization remains on every server operation.
export const groupWorkspace = (source: number) =>
  request<GroupWorkspace>(`${groupBase(source)}/workspace/summary`, 'GET')
// Opening a domain-owned connection initializes its one group without creating anything on GET.
export const ensureConnectionFilterGroup = (source: number) =>
  request<GroupRead>(`${groupBase(source)}/workspace/connection-domain`, 'POST')
export const createFilterGroup = (source: number, data: GroupInput) =>
  request<GroupRead>(groupBase(source), 'POST', data)
export const updateFilterGroup = (source: number, group: number, data: GroupUpdate) =>
  request<GroupRead>(groupPath(source, group), 'PUT', data)
// Removal acknowledges the reviewed group revision and never deletes the source-level inclusion.
export const deleteFilterGroup = (source: number, group: number, revision: number) =>
  request<void>(`${groupPath(source, group)}?revision=${revision}`, 'DELETE')
export const groupPolicies = (source: number, group: number) =>
  request<FilterGroupPolicyRead[]>(`${groupPath(source, group)}/policies`, 'GET')
// Domain labels are descriptive context; membership is still explicitly approved by administrators.
export const searchGroupMemberOptions = (
  source: number,
  group: number,
  search: string,
  signal?: AbortSignal,
) =>
  request<GroupMemberOptions>(
    `${groupPath(source, group)}/member-options?${new URLSearchParams({ search, limit: '20' })}`,
    'GET',
    undefined,
    undefined,
    signal,
  )
// Administrators explicitly approve editors; group members cannot expand this permission list.
export const setGroupMembers = (source: number, group: number, data: GroupMembersInput) =>
  request<GroupRead>(`${groupPath(source, group)}/members`, 'PUT', data)
// Filters are applied before pagination; cancellation prevents an old group's history appearing in a new one.
export const groupActivity = (
  source: number,
  group: number,
  offset = 0,
  category: ActivityCategory = 'all',
  signal?: AbortSignal,
  limit = 30,
) =>
  request<GroupActivity[]>(
    `${groupPath(source, group)}/activity?${new URLSearchParams({ offset: String(offset), limit: String(limit), category })}`,
    'GET',
    undefined,
    undefined,
    signal,
  )
export const groupRuns = (
  source: number,
  group: number,
  offset = 0,
  signal?: AbortSignal,
  limit = 50,
) =>
  request<GroupRunRead[]>(
    `${groupPath(source, group)}/runs?offset=${offset}&limit=${limit}`,
    'GET',
    undefined,
    undefined,
    signal,
  )
export function filterGroupDecisions(
  source: number,
  group: number,
  options: {
    policy_id?: number
    search?: string
    status?: string
    offset?: number
    parent_identity?: string
    context?: boolean
  } = {},
  signal?: AbortSignal,
) {
  // Server filtering precedes pagination; expanding a node requests only that exact parent.
  const query = new URLSearchParams(
    Object.entries(options)
      .filter(([, value]) => value !== undefined)
      .map(([key, value]) => [key, String(value)]),
  )
  return request<FilterGroupPage>(
    `${groupPath(source, group)}/decisions?${query}`,
    'GET',
    undefined,
    undefined,
    signal,
  )
}
// Save applies a validated filter set atomically, guarded by the current group and active version.
export const saveGroupFilters = (source: number, group: number, data: GroupSaveInput) =>
  request<FilterGroupPolicyRead>(`${groupPath(source, group)}/filters`, 'PUT', data)
export const saveFilterGroupPolicy = (
  source: number,
  group: number,
  settings: FilterGroupPolicyInput,
  policy?: FilterGroupPolicyRead,
) =>
  request<FilterGroupPolicyRead>(
    `${groupPath(source, group)}/policies${policy ? `/${policy.id}` : ''}`,
    policy ? 'PUT' : 'POST',
    { settings, ...(policy ? { revision: policy.revision } : {}) },
  )
export const previewGroup = (source: number, group: number, policy: number) =>
  request<GroupPreview>(`${groupPath(source, group)}/policies/${policy}/preview`, 'POST')
export const publishGroup = (source: number, group: number, policy: number, token: string) =>
  request<FilterGroupPolicyRead>(`${groupPath(source, group)}/policies/${policy}/publish`, 'POST', {
    preview_token: token,
  })
export const groupImpacts = (
  source: number,
  group: number,
  policy: number,
  category: 'domain_changes' | 'leaving_scope' | 'ownership_exceptions',
  offset = 0,
) =>
  request<AssetImpactPage>(
    `${groupPath(source, group)}/policies/${policy}/impacts?${new URLSearchParams({ category, offset: String(offset), limit: '20' })}`,
    'GET',
  )
export function copyGroupSettings(policy?: FilterGroupPolicyRead): GroupDraft {
  // Local edits never mutate historical response objects or published policy versions.
  return cloneGroupSettings({
    default_scan_action: 'include',
    unmatched_domain_action: 'source_default',
    scope_rules: policy?.settings.scope_rules ?? [],
    domain_rules: policy?.settings.domain_rules ?? [],
  })
}

export function cloneGroupSettings(settings: GroupDraft): GroupDraft {
  // Cloning JSON inputs also removes Vue proxy wrappers before asynchronous requests.
  return JSON.parse(JSON.stringify(settings)) as GroupDraft
}

// Candidate preview is a cancellable, side-effect-free computation; it never saves the current editor.
export const previewGroupFilter = (
  source: number,
  group: number,
  data: FilterPreviewInput,
  signal?: AbortSignal,
) =>
  request<FilterPreviewRead>(
    `${groupPath(source, group)}/filter-preview`,
    'POST',
    data,
    undefined,
    signal,
  )
