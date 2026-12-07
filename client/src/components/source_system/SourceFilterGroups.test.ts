import { mount, flushPromises } from '@vue/test-utils'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { listDomains } from '../../services/domains'
import SourceFilterGroups from './SourceFilterGroups.vue'
import { actionDecision, resolveActionDecision } from '../../composables/useActionConfirmation'
import FilterGroupContainers from './FilterGroupContainers.vue'
import FilterGroupRules from './FilterGroupRules.vue'
import FilterGroupDecisionPopover from './FilterGroupDecisionPopover.vue'
import type { FilterGroupDecision } from '../../services/generated/filter_group_decision'
import * as api from '../../services/sourceFilterGroups'
import { publishedSourceRules } from '../../services/sourceScanPolicies'
import type { GroupRead } from '../../services/generated/group_read'
import type { GroupWorkspace } from '../../services/generated/group_workspace'
import type { SourceSystemDetailRead } from '../../services/generated/source_system_detail_read'
import profiles from '../../testFixtures/connectorProfiles.json'

vi.mock('../../services/sourceFilterGroups', async (original) => ({
  ...(await original<typeof import('../../services/sourceFilterGroups')>()),
  ensureConnectionFilterGroup: vi.fn(),
  groupWorkspace: vi.fn(),
  groupPolicies: vi.fn(async () => []),
  previewGroup: vi.fn(),
  groupImpacts: vi.fn(),
  groupActivity: vi.fn(async () => []),
  groupRuns: vi.fn(async () => []),
  filterGroupDecisions: vi.fn(async () => ({ items: [], total: 0 })),
  createFilterGroup: vi.fn(),
  saveGroupFilters: vi.fn(),
  deleteFilterGroup: vi.fn(),
  setGroupMembers: vi.fn(),
}))
vi.mock('../../services/sourceScanPolicies', () => ({ publishedSourceRules: vi.fn() }))
vi.mock('../../services/domains', () => ({ listDomains: vi.fn(async () => []) }))
vi.mock('../../services/auth', async (original) => ({
  ...(await original<typeof import('../../services/auth')>()),
  searchUserOwnerOptions: vi.fn(async () => ({ items: [], total: 0 })),
}))
const key = '10000000-0000-4000-8000-000000000001'
const group: GroupRead = {
  id: 4,
  source_system_id: 13,
  name: 'Banking catalogs',
  source_rule_key: key,
  description: '',
  active: true,
  revision: 1,
  active_policy_id: null,
  author_id: 62,
  created_at: '2026-11-17',
  updated_at: '2026-11-17',
  scope_count: 15,
  published_version: null,
  source_rule: {
    key,
    name: 'Banking inclusion',
    rules: [
      {
        name: 'Banking inclusion',
        kind: 'catalog',
        match: 'glob',
        pattern: 'banking_*',
        action: 'include',
      },
    ],
    domain_kind: 'domain',
    domain_id: 7,
    domain_name: 'Banking',
    connected_group_id: 4,
  },
  members: [{ user_id: 38, name: 'Giulia Romano', is_disabled: false }],
  capabilities: { administer: true, edit_policy: true, publish_policy: true, reason: '' },
}
const workspace: GroupWorkspace = {
  groups: [group],
  can_create: true,
  can_view_platform_policy: true,
  delegated_catalogs: 15,
  boundary_conflicts: 0,
  inclusion_rules: [group.source_rule!],
}
const wrappers: ReturnType<typeof mount>[] = []
function render() {
  // Exercise the actual workspace and child controls with server-owned capabilities.
  const wrapper = mount(SourceFilterGroups, {
    props: { source: { id: 13, name: 'Unity Catalog' } as SourceSystemDetailRead },
    attachTo: document.body,
  })
  wrappers.push(wrapper)
  return wrapper
}
beforeEach(() => {
  vi.mocked(api.saveGroupFilters).mockReset()
  window.history.replaceState(null, '', '#admin/technical-metadata/source-systems/13/filter-groups')
  vi.mocked(api.groupWorkspace).mockResolvedValue(workspace)
  vi.mocked(api.groupPolicies).mockResolvedValue([])
  vi.mocked(api.filterGroupDecisions).mockResolvedValue({ items: [], total: 0 })
})
afterEach(() => {
  wrappers.splice(0).forEach((wrapper) => wrapper.unmount())
  resolveActionDecision(false)
  vi.clearAllMocks()
})
describe('Rule-connected Filter Group workspace', () => {
  it('opens the selected group and filter tab from the current URL', async () => {
    window.history.replaceState(
      null,
      '',
      '#admin/technical-metadata/source-systems/13/filter-groups?group=4&groupTab=rules',
    )
    const wrapper = render()
    await flushPromises()
    expect(wrapper.find('[aria-label="Filter Groups"]').exists()).toBe(true)
    expect(wrapper.findComponent(FilterGroupRules).exists()).toBe(true)
    expect(window.location.hash).toContain('/filter-groups?group=4&groupTab=rules')
    expect(wrapper.get('.mg-heading').text()).not.toContain('Mapping group')
  })
  it.each([
    { edit_policy: false, publish_policy: true },
    { edit_policy: true, publish_policy: false },
  ])('does not retire Regex filters without both required permissions: %o', async (permissions) => {
    vi.mocked(api.groupWorkspace).mockResolvedValue({
      ...workspace,
      groups: [
        {
          ...group,
          active_policy_id: 11,
          capabilities: { ...group.capabilities, ...permissions },
        },
      ],
    })
    vi.mocked(api.groupPolicies).mockResolvedValue([
      {
        id: 11,
        source_system_id: 13,
        group_id: 4,
        version: 1,
        revision: 1,
        group_revision: 1,
        status: 'published',
        author_id: 62,
        created_at: '',
        updated_at: '',
        published_at: '',
        settings: {
          ...api.copyGroupSettings(),
          scope_rules: [
            {
              id: key,
              name: 'Old Regex',
              kind: 'table',
              match: 'regex',
              pattern: '^tmp_.*',
              action: 'exclude',
            },
          ],
        },
      },
    ])
    const wrapper = render()
    await wrapper.setProps({
      source: {
        id: 13,
        name: 'Unity Catalog',
        connector_configuration: profiles.find((profile) => profile.code === 'unity_catalog'),
      } as SourceSystemDetailRead,
    })
    await flushPromises()
    await wrapper
      .findAll('button')
      .find((button) => button.text() === 'Additional filters')!
      .trigger('click')
    await flushPromises()
    expect(api.saveGroupFilters).not.toHaveBeenCalled()
    expect(wrapper.text()).toContain('An editor with permission to apply filters must remove')
    expect(wrapper.findComponent(FilterGroupRules).exists()).toBe(false)
  })
  it('removes legacy Regex filters only after explicit confirmation, preserving cancellation, failure and history', async () => {
    const old: api.FilterGroupPolicyRead = {
      id: 11,
      source_system_id: 13,
      group_id: 4,
      version: 1,
      revision: 1,
      group_revision: 1,
      status: 'published',
      author_id: 62,
      created_at: '',
      updated_at: '',
      published_at: '',
      settings: {
        ...api.copyGroupSettings(),
        scope_rules: [
          {
            id: key,
            name: 'Old regex filter',
            kind: 'table',
            match: 'regex',
            pattern: '^tmp_.*',
            action: 'exclude',
          },
          {
            id: key.replace('1', '2'),
            name: 'Keep glob filter',
            kind: 'schema',
            match: 'glob',
            pattern: 'tmp_*',
            action: 'exclude',
          },
        ],
      },
    }
    vi.mocked(api.groupWorkspace).mockResolvedValue({
      ...workspace,
      groups: [{ ...group, active_policy_id: 11 }],
    })
    vi.mocked(api.groupPolicies).mockResolvedValue([old])
    vi.mocked(api.saveGroupFilters).mockRejectedValueOnce(new Error('Please retry removal'))
    const wrapper = render()
    await wrapper.setProps({
      source: {
        id: 13,
        name: 'Unity Catalog',
        connector_configuration: profiles.find((profile) => profile.code === 'unity_catalog'),
      } as SourceSystemDetailRead,
    })
    await flushPromises()
    expect(api.saveGroupFilters).not.toHaveBeenCalled()
    await wrapper
      .findAll('button')
      .find((button) => button.text() === 'Additional filters')!
      .trigger('click')
    await flushPromises()
    expect(api.saveGroupFilters).not.toHaveBeenCalled()
    const removeRegex = () =>
      wrapper.findAll('button').find((button) => button.text() === 'Remove legacy Regex filters')!
    await removeRegex().trigger('click')
    resolveActionDecision(false)
    await flushPromises()
    expect(api.saveGroupFilters).not.toHaveBeenCalled()
    await removeRegex().trigger('click')
    expect(actionDecision.value?.message).toContain('broaden')
    resolveActionDecision(true)
    await flushPromises()
    expect(wrapper.get('[role="alert"]').text()).toContain('Please retry removal')
    expect(api.saveGroupFilters).toHaveBeenCalledTimes(1)
    expect(api.saveGroupFilters).toHaveBeenCalledWith(
      13,
      4,
      expect.objectContaining({
        group_revision: 1,
        active_policy_id: 11,
        settings: expect.objectContaining({ scope_rules: [old.settings.scope_rules![1]] }),
      }),
    )
    const saved = {
      ...old,
      id: 12,
      version: 2,
      settings: { ...old.settings, scope_rules: [old.settings.scope_rules![1]] },
    }
    vi.mocked(api.saveGroupFilters).mockImplementationOnce(async () => {
      vi.mocked(api.groupWorkspace).mockResolvedValue({
        ...workspace,
        groups: [{ ...group, revision: 2, active_policy_id: 12 }],
      })
      vi.mocked(api.groupPolicies).mockResolvedValue([saved, old])
      return saved
    })
    await removeRegex().trigger('click')
    resolveActionDecision(true)
    await flushPromises()
    expect(api.saveGroupFilters).toHaveBeenCalledTimes(2)
    expect(wrapper.text()).toContain('Existing Regex filters removed')
    expect(wrapper.text()).toContain('Keep glob filter')
    expect(wrapper.text()).not.toContain('Old regex filter')
    expect(
      wrapper
        .findAll('select[aria-label="Match type"] option')
        .map((option) => option.attributes('value')),
    ).toEqual(['exact', 'glob'])
    expect(old.settings.scope_rules).toHaveLength(2)
    expect(old.settings.scope_rules![0].match).toBe('regex')
  })

  it('saves validated filters in one request and refreshes the active version', async () => {
    // Applying filters never invokes draft review or a separate publish command.
    const wrapper = render()
    await flushPromises()
    await wrapper
      .findAll('button')
      .find((button) => button.text() === 'Additional filters')!
      .trigger('click')
    await flushPromises()
    const settings = api.copyGroupSettings()
    const saved: api.FilterGroupPolicyRead = {
      id: 21,
      source_system_id: 13,
      group_id: 4,
      version: 2,
      revision: 1,
      group_revision: 1,
      status: 'published',
      settings,
      author_id: 62,
      published_at: '2026-11-17',
      created_at: '',
      updated_at: '',
    }
    vi.mocked(api.saveGroupFilters).mockImplementationOnce(async () => {
      vi.mocked(api.groupWorkspace).mockResolvedValue({
        ...workspace,
        groups: [{ ...group, revision: 2, active_policy_id: 21, published_version: 2 }],
      })
      vi.mocked(api.groupPolicies).mockResolvedValue([saved])
      return saved
    })
    expect(await wrapper.findComponent(FilterGroupRules).props('save')(settings)).toBe(true)
    await flushPromises()
    expect(api.saveGroupFilters).toHaveBeenCalledWith(13, 4, {
      settings,
      group_revision: 1,
      active_policy_id: null,
    })
    expect(api.previewGroup).not.toHaveBeenCalled()
    expect(wrapper.text()).toContain('Changes apply immediately')
    expect(wrapper.text()).toContain('Saved filters v2')
    expect(wrapper.text()).not.toContain('Discard draft')
  })
  it('keeps rejected local input when immediate validation fails', async () => {
    // A server validation error neither advances the active version nor starts publication.
    const wrapper = render()
    await flushPromises()
    await wrapper
      .findAll('button')
      .find((button) => button.text() === 'Additional filters')!
      .trigger('click')
    await flushPromises()
    vi.mocked(api.saveGroupFilters).mockRejectedValueOnce(new Error('Filters overlap'))
    expect(
      await wrapper.findComponent(FilterGroupRules).props('save')(api.copyGroupSettings()),
    ).toBe(false)
    await flushPromises()
    expect(wrapper.get('[role="alert"]').text()).toContain('Filters overlap')
    expect(api.previewGroup).not.toHaveBeenCalled()
  })
  it('opens and reloads the historical filter version even with a newer draft', async () => {
    // The explicit version in the URL outranks a newer editable draft.
    const published: api.FilterGroupPolicyRead = {
      id: 11,
      source_system_id: 13,
      group_id: 4,
      version: 1,
      revision: 1,
      group_revision: 1,
      status: 'published',
      settings: {
        scope_rules: [
          {
            name: 'Historical exclusion',
            kind: 'catalog',
            pattern: 'old_*',
            match: 'glob',
            action: 'exclude',
          },
        ],
      },
      author_id: 62,
      published_at: '2026-11-17',
      created_at: '',
      updated_at: '',
    }
    const newer: api.FilterGroupPolicyRead = {
      ...published,
      id: 12,
      version: 2,
      status: 'draft',
      settings: { scope_rules: [] },
    }
    vi.mocked(api.groupPolicies).mockResolvedValue([newer, published])
    window.history.replaceState(
      null,
      '',
      '#admin/technical-metadata/source-systems/13/filter-groups?group=4&groupTab=history',
    )
    const wrapper = render()
    await flushPromises()
    await wrapper.get('button[aria-label="View filters for version 1"]').trigger('click')
    await flushPromises()
    expect(wrapper.findComponent(FilterGroupRules).props('settings').scope_rules[0].pattern).toBe(
      'old_*',
    )
    expect(window.location.hash).toContain('groupPolicy=11')
    wrapper.unmount()
    wrappers.pop()
    const reloaded = render()
    await flushPromises()
    expect(reloaded.findComponent(FilterGroupRules).props('settings').scope_rules[0].pattern).toBe(
      'old_*',
    )
  })

  it('inherits the source inclusion with no second policy or assignment grants', async () => {
    const wrapper = render()
    await flushPromises()
    expect(wrapper.text()).toContain('Connected to Banking inclusion')
    expect(wrapper.text()).toContain('15 matching catalogs')
    expect(wrapper.text()).toContain('Inherited Data Domain')
    // Scope guidance is an optional explanation rather than a permanent workspace notice.
    const help = wrapper.get('[popover]')
    expect(help.text()).toContain('New catalogs matching the connected inclusion')
    expect(
      wrapper
        .get('button[aria-label="About inherited scope and assignment"]')
        .attributes('popovertarget'),
    ).toBe(help.attributes('id'))
    expect(
      wrapper.findAll('.mg-info').some((notice) => notice.text().includes('New catalogs')),
    ).toBe(false)
    expect(wrapper.text()).toContain('Source rule inherited')
    expect(wrapper.text()).not.toContain('Permitted assignments')
    expect(wrapper.text()).not.toContain('Approved boundaries')
    await wrapper
      .findAll('button')
      .find((button) => button.text() === 'Additional filters')!
      .trigger('click')
    await flushPromises()
    expect(wrapper.text()).toContain('No additional filters')
    expect(wrapper.find('option[value="domain"]').exists()).toBe(false)
  })

  it('ignores legacy drafts and exposes immediate save without publication controls', async () => {
    // Browsing published scope never exposes draft editing, discard or publication controls.
    const draft = {
      id: 12,
      source_system_id: 13,
      group_id: 4,
      version: 1,
      revision: 1,
      group_revision: 1,
      status: 'draft',
      settings: api.copyGroupSettings(),
      author_id: 62,
      published_at: null,
      created_at: '',
      updated_at: '',
    }
    vi.mocked(api.groupPolicies).mockResolvedValue([draft])
    vi.mocked(api.previewGroup).mockResolvedValue({
      token: 'review',
      included: 1,
      excluded: 0,
      pending: 0,
      conflicts: 0,
      domain_changes: 0,
      leaving_scope: 0,
    })
    vi.mocked(api.groupImpacts).mockResolvedValue({ items: [], total: 0 })
    const wrapper = render()
    await flushPromises()
    expect(wrapper.find('.mg-footer').exists()).toBe(false)
    expect(wrapper.text()).not.toContain('Add exclusion filter')
    expect(vi.mocked(api.filterGroupDecisions).mock.calls.slice(-1)[0]?.[2]).not.toHaveProperty(
      'policy_id',
    )
    await wrapper
      .findAll('button')
      .find((button) => button.text() === 'Additional filters')!
      .trigger('click')
    await flushPromises()
    expect(wrapper.find('.mg-footer').exists()).toBe(false)
    expect(wrapper.text()).not.toContain('Discard draft')
    expect(wrapper.text()).not.toContain('Preview & publish filters')
    expect(wrapper.text()).toContain('Validate and save')
    expect(wrapper.text()).not.toContain('Draft')
    expect(wrapper.findComponent(FilterGroupRules).props('settings').scope_rules).toEqual([])
  })
  it('expands published catalog schemas without selection or rule-editing controls', async () => {
    // Exact-parent expansion remains available while all mutation controls are removed.
    const catalog: FilterGroupDecision = {
      container: {
        kind: 'catalog',
        name: 'banking_cards',
        canonical_identity: 'unity_catalog://demo/banking_cards',
      },
      children_count: 1,
      decision: { eligible: true, domain_kind: 'domain', domain_id: 7, filter_group_id: 4 },
      editable: true,
      access: 'editable',
      assignment_source: 'inherited_rule',
      reason: 'Editable within approved group boundaries',
      state: 'included',
    }
    const schema: FilterGroupDecision = {
      ...catalog,
      children_count: 0,
      container: {
        kind: 'schema',
        name: 'accounts',
        canonical_identity: 'unity_catalog://demo/banking_cards/accounts',
        parent_identity: catalog.container.canonical_identity,
      },
    }
    vi.mocked(api.filterGroupDecisions)
      .mockResolvedValueOnce({ items: [catalog], total: 1 })
      .mockResolvedValueOnce({ items: [schema], total: 1 })
    const wrapper = mount(FilterGroupContainers, {
      props: { sourceId: 13, group, domainName: () => 'Banking', refresh: 0 },
    })
    wrappers.push(wrapper)
    await flushPromises()
    expect(wrapper.text()).not.toContain('Why?')
    expect(wrapper.find('input[type="checkbox"][aria-label^="Select"]').exists()).toBe(false)
    expect(wrapper.find('form').exists()).toBe(false)
    await wrapper.get('button[aria-label="Expand banking_cards"]').trigger('click')
    await flushPromises()
    expect(wrapper.text()).toContain('accounts')
    expect(api.filterGroupDecisions).toHaveBeenLastCalledWith(
      13,
      4,
      expect.objectContaining({ parent_identity: catalog.container.canonical_identity }),
    )
    await wrapper.get('button[aria-label="Expand banking_cards"]').trigger('click')
    await flushPromises()
    expect(wrapper.text()).not.toContain('accounts')
  })
  it.each(['included', 'source exclusion', 'group exclusion', 'outside group'] as const)(
    'explains %s scope in business language',
    async (scenario) => {
      // Readers see the administrator's pattern and destination rather than internal diagnostic strings.
      const row: FilterGroupDecision = {
        container: {
          kind: 'catalog',
          name: 'banking_cards',
          canonical_identity: 'unity_catalog://demo/banking_cards',
        },
        decision: {
          eligible: scenario === 'included',
          domain_kind: 'domain',
          domain_id: 7,
          filter_group_id: scenario === 'outside group' ? 99 : 4,
          platform_locked: scenario === 'source exclusion',
          group_rule_index: scenario === 'group exclusion' ? 0 : null,
        },
        editable: true,
        access: 'editable',
        assignment_source: 'inherited_rule',
        reason: 'Editable within approved group boundaries',
        state: scenario === 'included' ? 'included' : 'excluded',
      }
      const explainedGroup = {
        ...group,
        source_rule: {
          ...group.source_rule!,
          rules: [{ ...group.source_rule!.rules[0], pattern: 'banking_*' }],
        },
      }
      const wrapper = mount(FilterGroupDecisionPopover, {
        props: { row, group: explainedGroup, domainName: () => 'Banking' },
      })
      wrappers.push(wrapper)
      await wrapper.get('button').trigger('click')
      await flushPromises()
      const text = document.querySelector('[role="tooltip"]')?.textContent ?? ''
      if (scenario === 'outside group') expect(text).toContain('outside the scope')
      else {
        expect(text).toContain('An administrator configured')
        expect(text).toContain('banking_*')
        expect(text).toContain('Banking Data Domain')
      }
      if (scenario === 'source exclusion') expect(text).toContain('source-level exclusion')
      if (scenario === 'group exclusion') expect(text).toContain('additional filter')
      expect(text).not.toContain('Editable within approved group boundaries')
      expect(text).not.toContain('unity_catalog://')
    },
  )
  it('edits the group belonging to the clicked left-hand card', async () => {
    // The action selects its own group instead of editing whichever group was open previously.
    const second = {
      ...group,
      id: 5,
      name: 'Customer catalogs',
      source_rule_key: '20000000-0000-4000-8000-000000000002',
    }
    vi.mocked(api.groupWorkspace).mockResolvedValue({ ...workspace, groups: [group, second] })
    const wrapper = render()
    await flushPromises()
    expect(wrapper.find('.mg-selected > .mg-heading button').exists()).toBe(false)
    await wrapper.get('button[aria-label="Edit Customer catalogs"]').trigger('click')
    await flushPromises()
    const form = wrapper.get('form[aria-label="Filter Group form"]')
    expect(form.get<HTMLInputElement>('input').element.value).toBe('Customer catalogs')
    expect(
      wrapper.get('button[aria-label="Edit Customer catalogs"]').element.closest('.mg-group-entry'),
    ).not.toBeNull()
  })
  it('requires confirmation before deleting and refreshes the remaining group list', async () => {
    // Cancel preserves delegation; acceptance sends the exact reviewed group revision.
    const wrapper = render()
    await flushPromises()
    await wrapper.get('button[aria-label="Delete Banking catalogs"]').trigger('click')
    await flushPromises()
    expect(actionDecision.value?.message).toContain(
      'Source rules, scanned assets and published policy history will be kept',
    )
    expect(api.deleteFilterGroup).not.toHaveBeenCalled()
    resolveActionDecision(false)
    await flushPromises()
    expect(api.deleteFilterGroup).not.toHaveBeenCalled()
    await wrapper.get('button[aria-label="Delete Banking catalogs"]').trigger('click')
    await flushPromises()
    vi.mocked(api.groupWorkspace).mockResolvedValue({ ...workspace, groups: [] })
    resolveActionDecision(true)
    await flushPromises()
    expect(api.deleteFilterGroup).toHaveBeenCalledWith(13, 4, 1)
    expect(wrapper.text()).toContain('No Filter Groups yet')
    expect(window.location.hash).not.toContain('group=4')
  })
  it('keeps a group visible when removal fails', async () => {
    // A stale or fenced deletion stays an actionable error rather than disappearing optimistically.
    vi.mocked(api.deleteFilterGroup).mockRejectedValueOnce(
      new Error('Filter Group revision is stale'),
    )
    const wrapper = render()
    await flushPromises()
    await wrapper.get('button[aria-label="Delete Banking catalogs"]').trigger('click')
    await flushPromises()
    resolveActionDecision(true)
    await flushPromises()
    expect(wrapper.find('button[aria-label="Delete Banking catalogs"]').exists()).toBe(true)
    expect(wrapper.get('[role="alert"]').text()).toContain('Filter Group revision is stale')
  })
  it('starts group creation directly from its published inclusion', async () => {
    const parent = { ...group.source_rule!, connected_group_id: null }
    vi.mocked(api.groupWorkspace).mockResolvedValue({
      ...workspace,
      groups: [],
      inclusion_rules: [parent],
    })
    vi.mocked(publishedSourceRules).mockResolvedValue({
      policy_id: 2,
      version: 1,
      rules: [
        {
          id: 1,
          name: 'Banking inclusion',
          kind: 'catalog',
          match: 'glob',
          pattern: 'banking_*',
          action: 'include',
          category: 'scope',
          logical_key: key,
          filter_groups: [],
        },
      ],
    })
    const wrapper = render()
    await flushPromises()
    await wrapper
      .findAll('button')
      .find((button) => button.text() === 'View Mapping rules')!
      .trigger('click')
    await flushPromises()
    await wrapper
      .findAll('button')
      .find(
        (button) => button.attributes('aria-label') === 'Create Filter Group for Banking inclusion',
      )!
      .trigger('click')
    await flushPromises()
    expect(
      wrapper.get<HTMLSelectElement>('form[aria-label="Filter Group form"] select').element.value,
    ).toBe(key)
    expect(wrapper.find('dialog').exists()).toBe(false)
    expect(wrapper.text()).not.toContain('Responsible Application Domain')
  })
  it('allows an explicit editor to filter without granting source or membership administration', async () => {
    vi.mocked(api.groupWorkspace).mockResolvedValue({
      ...workspace,
      can_create: false,
      can_view_platform_policy: false,
      inclusion_rules: [],
      groups: [{ ...group, capabilities: { ...group.capabilities, administer: false } }],
    })
    const wrapper = render()
    await flushPromises()
    expect(wrapper.text()).not.toContain('Create Filter Group')
    expect(wrapper.find('button[aria-label^="Edit " ]').exists()).toBe(false)
    expect(wrapper.find('button[aria-label^="Delete " ]').exists()).toBe(false)
    expect(wrapper.text()).not.toContain('View Mapping rules')
    expect(wrapper.text()).not.toContain('Authorized users')
    expect(wrapper.text()).not.toContain('authorized users')
    expect(wrapper.text()).not.toContain('History')
    expect(wrapper.text()).not.toContain('Giulia Romano')
    expect(api.groupActivity).not.toHaveBeenCalled()
    expect(api.groupRuns).not.toHaveBeenCalled()
    await wrapper
      .findAll('button')
      .find((button) => button.text() === 'Additional filters')!
      .trigger('click')
    await flushPromises()
    expect(wrapper.getComponent(FilterGroupRules).props('editable')).toBe(true)
  })
  it.each(['members', 'history'])(
    'does not open a privileged %s bookmark for an editor',
    async (tab) => {
      vi.mocked(api.groupWorkspace).mockResolvedValue({
        ...workspace,
        groups: [{ ...group, capabilities: { ...group.capabilities, administer: false } }],
      })
      window.history.replaceState(
        null,
        '',
        `#admin/technical-metadata/source-systems/13/filter-groups?group=4&groupTab=${tab}`,
      )
      const wrapper = render()
      await flushPromises()
      expect(wrapper.findComponent(FilterGroupContainers).exists()).toBe(true)
      expect(wrapper.text()).not.toContain('Giulia Romano')
      expect(api.groupActivity).not.toHaveBeenCalled()
      expect(api.groupRuns).not.toHaveBeenCalled()
      expect(window.location.hash).toContain('groupTab=containers')
    },
  )
  it('searches and switches between every accessible group without carrying another group policy', async () => {
    const second = { ...group, id: 8, name: 'Mortgages', active_policy_id: null }
    vi.mocked(api.groupWorkspace).mockResolvedValue({
      ...workspace,
      groups: [group, second].map((row) => ({
        ...row,
        capabilities: { ...row.capabilities, administer: false },
      })),
    })
    const wrapper = render()
    await flushPromises()
    expect(
      wrapper
        .get('button[aria-label="Select Filter Group Banking catalogs"]')
        .attributes('aria-current'),
    ).toBe('true')
    await wrapper.get('input[type="search"]').setValue('mortgages')
    expect(wrapper.find('button[aria-label="Select Filter Group Banking catalogs"]').exists()).toBe(
      false,
    )
    await wrapper.get('button[aria-label="Select Filter Group Mortgages"]').trigger('click')
    await flushPromises()
    expect(api.groupPolicies).toHaveBeenLastCalledWith(13, 8)
    expect(wrapper.getComponent(FilterGroupContainers).props('group').id).toBe(8)
    expect(window.location.hash).toContain('group=8')
    await wrapper.get('input[type="search"]').setValue('')
    expect(wrapper.findAll('.mg-group-choice')).toHaveLength(2)
    expect(wrapper.text()).not.toContain('Authorized users')
  })
  it('rejects inaccessible bookmarks rather than silently selecting the first group', async () => {
    window.history.replaceState(
      null,
      '',
      '#admin/technical-metadata/source-systems/13/filter-groups?group=999',
    )
    const wrapper = render()
    await flushPromises()
    expect(wrapper.get('[role="alert"]').text()).toContain('Filter Group not available')
    expect(wrapper.findComponent(FilterGroupContainers).exists()).toBe(false)
    expect(api.groupPolicies).not.toHaveBeenCalled()
    expect(window.location.hash).toContain('group=999')
    await wrapper.get('button[aria-label="Select Filter Group Banking catalogs"]').trigger('click')
    await flushPromises()
    expect(wrapper.findComponent(FilterGroupContainers).exists()).toBe(true)
    expect(wrapper.find('[role="alert"]').exists()).toBe(false)
  })
  it('enforces access again after hash navigation in an already mounted workspace', async () => {
    const wrapper = render()
    await flushPromises()
    window.history.replaceState(
      null,
      '',
      '#admin/technical-metadata/source-systems/13/filter-groups?group=999',
    )
    window.dispatchEvent(new HashChangeEvent('hashchange'))
    await flushPromises()
    expect(wrapper.get('[role="alert"]').text()).toContain('Filter Group not available')
    expect(wrapper.findComponent(FilterGroupContainers).exists()).toBe(false)
    expect(api.groupPolicies).toHaveBeenCalledTimes(1)
  })
})

it('explains inherited scan scope to administrators and delegated team members', async () => {
  // The explanation is available without administrator-only create or mapping controls.
  vi.mocked(api.groupWorkspace).mockResolvedValue({
    ...workspace,
    can_create: false,
    can_view_platform_policy: false,
  })
  const wrapper = render()
  await flushPromises()
  const information = wrapper.get('.mg-introduction')
  expect(information.text()).toContain('Let teams refine what gets scanned')
  expect(information.findAll('ol li')).toHaveLength(3)
  expect(information.text()).toContain('Administrators and authorized group members')
  expect(information.text()).toContain(
    'They cannot add catalogs outside the Mapping group or replace the Source system’s configured Data Domain mappings.',
  )
  expect(wrapper.get('.mg-heading').text()).not.toContain('Create Filter Group')
})

it('explains the catalog mapping prerequisite and hides every new-group entry point', async () => {
  // Source administration alone cannot create filters without a published assigned catalog inclusion.
  vi.mocked(api.groupWorkspace).mockResolvedValue({ ...workspace, groups: [], inclusion_rules: [] })
  vi.mocked(publishedSourceRules).mockResolvedValue({
    policy_id: 2,
    version: 1,
    rules: [
      {
        id: 1,
        name: 'Unassigned inclusion',
        kind: 'catalog',
        match: 'glob',
        pattern: '*',
        action: 'include',
        category: 'scope',
        logical_key: key,
        filter_groups: [],
      },
    ],
  })
  const wrapper = render()
  await flushPromises()
  expect(wrapper.findAll('button').some((button) => button.text() === 'Create Filter Group')).toBe(
    false,
  )
  expect(wrapper.find('form[aria-label="Filter Group form"]').exists()).toBe(false)
  expect(wrapper.get('[role="status"].mg-info').text()).toContain(
    'first create and publish a catalog Mapping rule with a Data Domain assignment',
  )
  await wrapper
    .findAll('button')
    .find((button) => button.text() === 'View Mapping rules')!
    .trigger('click')
  await flushPromises()
  expect(wrapper.find('button.source-rules-create').exists()).toBe(false)
  expect(api.createFilterGroup).not.toHaveBeenCalled()
})

it('offers creation again when a published catalog mapping with an assignment is available', async () => {
  // The existing server-provided inclusion list remains the authority for assignable mapping scope.
  vi.mocked(api.groupWorkspace).mockResolvedValue({
    ...workspace,
    groups: [],
    inclusion_rules: [{ ...group.source_rule!, connected_group_id: null }],
  })
  const wrapper = render()
  await flushPromises()
  expect(wrapper.text()).not.toContain('first create and publish')
  await wrapper
    .findAll('button')
    .find((button) => button.text() === 'Create Filter Group')!
    .trigger('click')
  expect(wrapper.get('form[aria-label="Filter Group form"]').text()).toContain(
    'Banking inclusion → Banking',
  )
})

it('preserves editing an existing Filter Group when its source mapping is unavailable', async () => {
  // Removing a creation prerequisite must not hide retained group administration.
  vi.mocked(api.groupWorkspace).mockResolvedValue({
    ...workspace,
    inclusion_rules: [],
    groups: [{ ...group, source_rule: null }],
  })
  const wrapper = render()
  await flushPromises()
  await wrapper.get('button[aria-label="Edit Banking catalogs"]').trigger('click')
  await flushPromises()
  expect(wrapper.get('form[aria-label="Filter Group form"]').text()).toContain(
    'Unavailable source inclusion (retained)',
  )
  expect(wrapper.findAll('button').some((button) => button.text() === 'Create Filter Group')).toBe(
    false,
  )
})

it('selects one mapped Data Domain in a hierarchy and sends its identity', async () => {
  // Unmapped ancestors organize subdomains without granting them a Filter Group.
  vi.mocked(listDomains).mockResolvedValue([
    {
      id: 1,
      name: 'Finance',
      parent_domain_id: null,
      description: '',
      functional_owner_id: 1,
      icon: null,
    },
    {
      id: 7,
      name: 'Banking',
      parent_domain_id: 1,
      description: '',
      functional_owner_id: 1,
      icon: null,
    },
    {
      id: 8,
      name: 'Insurance',
      parent_domain_id: 1,
      description: '',
      functional_owner_id: 1,
      icon: null,
    },
    {
      id: 9,
      name: 'Unmapped',
      parent_domain_id: null,
      description: '',
      functional_owner_id: 1,
      icon: null,
    },
  ])
  vi.mocked(api.groupWorkspace).mockResolvedValue({
    ...workspace,
    groups: [],
    inclusion_rules: [
      { ...group.source_rule!, key: '7', name: 'Banking', connected_group_id: null },
      {
        ...group.source_rule!,
        key: '8',
        domain_id: 8,
        domain_name: 'Insurance',
        name: 'Insurance',
        connected_group_id: 42,
      },
    ],
  })
  vi.mocked(api.createFilterGroup).mockResolvedValue({
    ...group,
    source_rule_key: null,
    domain_id: 7,
  })
  const wrapper = mount(SourceFilterGroups, {
    props: { source: { id: 13, source_type: 'unity_catalog' } as SourceSystemDetailRead },
  })
  wrappers.push(wrapper)
  await flushPromises()
  await wrapper
    .findAll('button')
    .find((button) => button.text() === 'Create Filter Group')!
    .trigger('click')
  expect(wrapper.find('input[maxlength="255"]').exists()).toBe(false)
  expect(wrapper.get('form').findAll('label')[0].text()).toContain('Data domain')
  const picker = wrapper.getComponent({ name: 'AppSelect' })
  expect(picker.props('mode')).toBe('tree')
  expect(picker.props('options')).toEqual(
    expect.arrayContaining([
      expect.objectContaining({ value: 1, label: 'Finance', disabled: true }),
      expect.objectContaining({ value: 7, label: 'Banking', parentValue: 1, disabled: false }),
      expect.objectContaining({ value: 8, label: 'Insurance', parentValue: 1, disabled: true }),
    ]),
  )
  expect(picker.props('options').some((option: { value: number }) => option.value === 9)).toBe(
    false,
  )
  await wrapper.get('form[aria-label="Filter Group form"]').trigger('submit')
  expect(api.createFilterGroup).not.toHaveBeenCalled()
  expect(wrapper.text()).toContain('Choose a Data Domain with mapped catalogs.')
  picker.vm.$emit('update:modelValue', 7)
  await wrapper.get('form[aria-label="Filter Group form"]').trigger('submit')
  expect(api.createFilterGroup).toHaveBeenCalledWith(
    13,
    expect.objectContaining({
      domain_id: 7,
      source_rule_key: null,
    }),
  )
})

it('requires a successful hierarchy read before selecting a Data Domain and supports retry', async () => {
  // Failed hierarchy reads remain visible and cannot silently turn the picker into a flat list.
  vi.mocked(listDomains).mockRejectedValueOnce(new Error('Unavailable')).mockResolvedValue([])
  const wrapper = mount(SourceFilterGroups, {
    props: { source: { id: 13, source_type: 'unity_catalog' } as SourceSystemDetailRead },
  })
  wrappers.push(wrapper)
  await flushPromises()
  await wrapper
    .findAll('button')
    .find((button) => button.text() === 'Create Filter Group')!
    .trigger('click')
  expect(wrapper.getComponent({ name: 'AppSelect' }).props('disabled')).toBe(true)
  expect(wrapper.text()).toContain('Unable to load the Data Domain hierarchy.')
  await wrapper
    .findAll('button')
    .find((button) => button.text() === 'Retry domain hierarchy')!
    .trigger('click')
  await flushPromises()
  expect(wrapper.getComponent({ name: 'AppSelect' }).props('disabled')).toBe(false)
})

it('opens the connection Domain group automatically and keeps ownership fixed', async () => {
  // No creation form, published mapping or manual group selection is needed for direct ownership.
  const owned = { ...group, name: 'Banking', domain_id: 7, source_rule_key: null }
  vi.mocked(api.ensureConnectionFilterGroup).mockResolvedValue(owned)
  vi.mocked(api.groupWorkspace).mockResolvedValue({
    ...workspace,
    groups: [owned],
    can_create: false,
    can_view_platform_policy: false,
  })
  const wrapper = mount(SourceFilterGroups, {
    props: {
      source: {
        id: 13,
        source_type: 'unity_catalog',
        data_domain_id: 7,
        data_domain_name: 'Banking',
      } as SourceSystemDetailRead,
    },
  })
  wrappers.push(wrapper)
  await flushPromises()
  expect(api.ensureConnectionFilterGroup).toHaveBeenCalledWith(13)
  expect(vi.mocked(api.ensureConnectionFilterGroup).mock.invocationCallOrder[0]).toBeLessThan(
    vi.mocked(api.groupWorkspace).mock.invocationCallOrder[0],
  )
  expect(wrapper.get('.mg-selected h3').text()).toBe('Banking')
  expect(wrapper.text()).not.toContain('Create Filter Group')
  expect(wrapper.text()).not.toContain('View Mapping rules')
  expect(wrapper.find('button[aria-label="Delete Banking"]').exists()).toBe(false)
  expect(window.location.hash).toContain('group=4&groupTab=containers')
  await wrapper.get('button[aria-label="Edit Banking"]').trigger('click')
  await flushPromises()
  expect(wrapper.getComponent({ name: 'AppSelect' }).props('disabled')).toBe(true)
  expect(api.createFilterGroup).not.toHaveBeenCalled()
})
