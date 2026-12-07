import { describe, expect, it, vi } from 'vitest'
import { reactive } from 'vue'
import { request } from './auth'
import {
  copyGroupSettings,
  deleteFilterGroup,
  ensureConnectionFilterGroup,
  searchGroupMemberOptions,
  filterGroupDecisions,
  saveFilterGroupPolicy,
  saveGroupFilters,
  publishGroup,
} from './sourceFilterGroups'
import type { FilterGroupPolicyRead } from './generated/filter_group_policy_read'
vi.mock('./auth', () => ({ request: vi.fn() }))
const policy: FilterGroupPolicyRead = {
  id: 7,
  source_system_id: 18,
  group_id: 2,
  version: 1,
  revision: 4,
  group_revision: 3,
  status: 'draft',
  settings: {
    default_scan_action: 'include',
    unmatched_domain_action: 'source_default',
    scope_rules: [
      {
        name: 'Approved customer catalog',
        kind: 'catalog',
        match: 'exact',
        pattern: 'customer_data',
        action: 'exclude',
      },
    ],
    domain_rules: [],
  },
  author_id: 61,
  published_at: null,
  created_at: '2026-11-07T12:00:00',
  updated_at: '2026-11-07T12:00:00',
}
describe('Delegated mapping API contracts', () => {
  it('sends a single atomic save with the group revision and active version', async () => {
    // The browser never creates or publishes a draft while saving an exclusion.
    const data = { settings: copyGroupSettings(), group_revision: 3, active_policy_id: 7 }
    await saveGroupFilters(18, 2, data)
    expect(request).toHaveBeenLastCalledWith(
      '/source-systems/18/filter-groups/2/filters',
      'PUT',
      data,
    )
  })
  it('clones Vue-wrapped rule inputs without mutating published history', () => {
    // Server rules remain independent of reactive editor changes.
    const historical = reactive(policy)
    const input = copyGroupSettings(historical)
    input.scope_rules[0].pattern = 'changed'
    expect(historical.settings.scope_rules![0].pattern).toBe('customer_data')
  })
  it('sends exact tree context and filters to the backend before pagination', async () => {
    // A page selection can never be confused with all matching containers.
    await filterGroupDecisions(18, 2, {
      policy_id: 7,
      parent_identity: 'unity_catalog://source/customer_data',
      search: 'customer',
      status: 'pending',
      offset: 30,
      context: true,
    })
    expect(request).toHaveBeenLastCalledWith(
      expect.stringContaining('/source-systems/18/filter-groups/2/decisions?'),
      'GET',
      undefined,
      undefined,
      undefined,
    )
    expect(vi.mocked(request).mock.lastCall![0]).toContain('offset=30')
  })
  it('requests a bounded contextual member search with cancellation', async () => {
    // User names and domain labels come from the group-authorized server contract.
    const signal = new AbortController().signal
    await searchGroupMemberOptions(18, 2, 'Adam & Alicja', signal)
    expect(request).toHaveBeenLastCalledWith(
      '/source-systems/18/filter-groups/2/member-options?search=Adam+%26+Alicja&limit=20',
      'GET',
      undefined,
      undefined,
      signal,
    )
  })
  it('acknowledges the group revision when deleting delegation', async () => {
    // A stale deletion cannot silently remove a group that another administrator changed.
    await deleteFilterGroup(18, 2, 3)
    expect(request).toHaveBeenLastCalledWith(
      '/source-systems/18/filter-groups/2?revision=3',
      'DELETE',
    )
  })
  it('preserves optimistic draft revisions and publication review tokens', async () => {
    // Changes to grants or rules can be rejected without silently overwriting a newer version.
    await saveFilterGroupPolicy(18, 2, copyGroupSettings(policy), policy)
    expect(request).toHaveBeenLastCalledWith(
      '/source-systems/18/filter-groups/2/policies/7',
      'PUT',
      expect.objectContaining({ revision: 4 }),
    )
    await publishGroup(18, 2, 7, 'fresh-review')
    expect(request).toHaveBeenLastCalledWith(
      '/source-systems/18/filter-groups/2/policies/7/publish',
      'POST',
      { preview_token: 'fresh-review' },
    )
  })
})

it('initializes the connection Domain group through an explicit POST', async () => {
  // Workspace reads never create records; opening direct-domain filtering uses the initialization action.
  await ensureConnectionFilterGroup(18)
  expect(request).toHaveBeenCalledWith(
    '/source-systems/18/filter-groups/workspace/connection-domain',
    'POST',
  )
})
