import { flushPromises, mount } from '@vue/test-utils'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import SourceCatalogWorklist from './SourceCatalogWorklist.vue'
import { listDomains } from '../../services/domains'
import { ApiError } from '../../services/auth'
import {
  catalogSnapshot,
  validateCatalogSnapshot,
  saveCatalogOperation,
} from '../../services/catalogReview'
import type { CatalogWorklist } from '../../services/catalogReview'
import { editablePolicy, type PolicyRead } from '../../services/sourceScanPolicies'
import { testSourceConnection, type SourceSystem } from '../../services/sourceSystems'
import { resolveUnsavedDecision, unsavedDecision } from '../../composables/useUnsavedChanges'

vi.mock('../../services/domains', () => ({ listDomains: vi.fn(async () => []) }))
vi.mock('../../services/sourceSystems', () => ({ testSourceConnection: vi.fn() }))

vi.mock('../../services/catalogReview', () => ({
  catalogSnapshot: vi.fn(),
  validateCatalogSnapshot: vi.fn(),
  saveCatalogOperation: vi.fn(),
  getCatalogEditor: vi.fn(async () => ({ revision: 0, base_policy_revision: 7, content: null })),
}))
const source: SourceSystem = {
  id: 42,
  code: 'unity',
  name: 'Unity local',
  source_type: 'unity_catalog',
  environment: null,
  description: null,
  external_url: null,
  application_owner_id: null,
  is_active: true,
  asset_count: 0,
  created_at: '',
  updated_at: '',
}
const policy: PolicyRead = {
  id: 2,
  source_system_id: 42,
  revision: 7,
  version: 2,
  status: 'draft',
  catalog_review_enabled: true,
  published_at: null,
  default_scan_action: 'exclude',
  unmatched_domain_action: 'unassigned',
  scope_rules: [],
  domain_rules: [],
  author_id: null,
  created_at: '',
  updated_at: '',
}
function listing(): CatalogWorklist {
  return {
    policy,
    enabled: true,
    total: 32,
    counts: { all: 32, needs_review: 29, included: 1, excluded: 1, conflicts: 1, resolved: 2 },
    items: Array.from({ length: 32 }, (_, id) => ({
      id: id + 1,
      name: `catalog_${String(id).padStart(2, '0')}`,
      identity: `unity/${id}`,
      state:
        id === 29 ? 'included' : id === 30 ? 'excluded' : id === 31 ? 'conflicts' : 'needs_review',
      decision: {
        eligible: id === 29,
        pending: id < 29,
        conflict: id === 31,
        domain_kind: 'unassigned',
        explanation: ['Server decision'],
      },
    })),
    rules: [],
    domains: [{ id: 2, name: 'Finance' }],
    allow_shared: true,
    allow_unassigned: true,
  }
}
const wrappers: ReturnType<typeof mount<typeof SourceCatalogWorklist>>[] = []
function setup() {
  const wrapper = mount(SourceCatalogWorklist, {
    props: { source, record: policy, busy: false, discovering: false },
    global: { stubs: { MarketplaceDialog: true, SourceScanMapping: true } },
  })
  wrappers.push(wrapper)
  return wrapper
}
function button(wrapper: ReturnType<typeof setup>, text: string) {
  const buttons = wrapper.findAll('button')
  return (buttons.find((entry) => entry.text() === text) ??
    buttons.find((entry) => entry.text().startsWith(text)))!
}
async function stageExclusion(wrapper: ReturnType<typeof setup>) {
  await button(wrapper, 'Exclude').trigger('click')
  await wrapper
    .get('input[placeholder="e.g. Exclude development catalogs"]')
    .setValue('Selected exclusions')
  await wrapper.get('form').trigger('submit')
}
beforeEach(() => {
  vi.clearAllMocks()
  vi.mocked(listDomains).mockResolvedValue([])
  vi.mocked(catalogSnapshot).mockResolvedValue(listing())
  vi.mocked(validateCatalogSnapshot).mockResolvedValue(listing())
})
afterEach(() => wrappers.splice(0).forEach((wrapper) => wrapper.unmount()))

describe('local catalog workspace', () => {
  it.each([
    [
      'the Banking catalog selection',
      [
        'bank_frtdl_dev',
        'bank_mortgages_dev',
        'bank_siba_dev',
        'bnkpaymentsdev',
        'bnksibadev',
        'bnkunifiedaggregatedlayerdev',
      ],
    ],
    ['a selection longer than a single expression', ['a'.repeat(200), 'b'.repeat(200)]],
  ])('shows and preserves every exact name when editing %s', async (_, names) => {
    const snapshot = listing()
    const key = 'banking-catalogs'
    snapshot.policy = {
      ...policy,
      scope_rules: names.map((pattern, index) => ({
        id: index + 1,
        name: 'Banking catalogs',
        kind: 'catalog',
        match: 'exact',
        action: 'include',
        enabled: true,
        logical_key: key,
        pattern,
      })),
      domain_rules: names.map((pattern, index) => ({
        id: index + 1,
        name: 'Banking catalogs',
        kind: 'catalog',
        match: 'exact',
        action: 'domain',
        domain_id: 2,
        enabled: true,
        logical_key: key,
        pattern,
      })),
    }
    snapshot.rules = [
      {
        key,
        name: 'Banking catalogs',
        match: 'exact',
        action: 'include',
        expression: names[0],
        names,
        domain_kind: 'domain',
        domain_id: 2,
        matching_catalogs: names.length,
      },
    ]
    snapshot.domains = [{ id: 2, name: 'Banking' }]
    vi.mocked(catalogSnapshot).mockResolvedValue(snapshot)
    const wrapper = setup()
    await flushPromises()
    await button(wrapper, 'Rules').trigger('click')
    await wrapper.get('button[aria-label="Edit rule Banking catalogs"]').trigger('click')
    const expression = wrapper.get<HTMLInputElement>('input[placeholder="e.g. dev_*"]')
    expect(expression.element.value).toBe(names.join(', '))
    expect(expression.element.readOnly).toBe(true)
    expect(expression.attributes('maxlength')).toBeUndefined()
    expect(wrapper.getComponent({ name: 'AppSelect' }).props('modelValue')).toBe('2')
    await wrapper
      .get('input[placeholder="e.g. Exclude development catalogs"]')
      .setValue('Updated Banking catalogs')
    await wrapper.get('form').trigger('submit')
    await button(wrapper, 'Validate staged rules').trigger('click')
    await flushPromises()
    expect(validateCatalogSnapshot).toHaveBeenCalledWith(
      42,
      2,
      expect.objectContaining({
        restore: expect.objectContaining({
          scope_rules: names.map((pattern) =>
            expect.objectContaining({ logical_key: key, pattern, action: 'include' }),
          ),
          domain_rules: names.map((pattern) =>
            expect.objectContaining({ logical_key: key, pattern, action: 'domain', domain_id: 2 }),
          ),
        }),
      }),
    )
    expect(saveCatalogOperation).not.toHaveBeenCalled()
  })

  it('suggests a rule name from all selected catalogs', async () => {
    const wrapper = setup()
    await flushPromises()
    await wrapper.get('input[aria-label="Select catalog catalog_00"]').setValue(true)
    await wrapper.get('input[aria-label="Select catalog catalog_01"]').setValue(true)
    await button(wrapper, 'Include & assign domain').trigger('click')
    await flushPromises()
    expect(
      wrapper.get<HTMLInputElement>('input[placeholder="e.g. Exclude development catalogs"]')
        .element.value,
    ).toBe('Include catalog_00, catalog_01')
  })

  it.each([
    ['', 'catalog_*', 'Enter a rule name.'],
    ['   ', 'catalog_*', 'Enter a rule name.'],
    ['Finance', '', 'Enter a catalog name or expression.'],
    ['Finance', '   ', 'Enter a catalog name or expression.'],
  ])(
    'explains why a rule with name %j and expression %j cannot be staged',
    async (name, expression, message) => {
      const wrapper = setup()
      await flushPromises()
      await wrapper.get('input[placeholder="e.g. Exclude development catalogs"]').setValue(name)
      await wrapper.get('input[placeholder="e.g. dev_*"]').setValue(expression)
      wrapper.getComponent({ name: 'AppSelect' }).vm.$emit('update:modelValue', 'unassigned')
      await wrapper.get('form').trigger('submit')
      expect(wrapper.get('.simplified-rule-form [role="alert"]').text()).toBe(message)
      expect(wrapper.find('.rule-feedback').exists()).toBe(false)
      expect(saveCatalogOperation).not.toHaveBeenCalled()
    },
  )

  it('samples the selected catalog using the saved connection without publishing rules', async () => {
    // Metadata testing is evidence about one selected catalog, independent of the working copy.
    vi.mocked(testSourceConnection).mockResolvedValue({
      success: true,
      checked_at: '',
      catalogs_visible: true,
      metadata_samples: [
        { kind: 'table', status: 'verified' },
        { kind: 'view', status: 'unavailable' },
      ],
    })
    const wrapper = setup()
    await flushPromises()
    await wrapper.get('button[aria-label="Details for catalog_00"]').trigger('click')
    await button(wrapper, 'Test catalog metadata').trigger('click')
    await flushPromises()
    expect(testSourceConnection).toHaveBeenCalledWith(42, 'catalog_00')
    expect(wrapper.text()).toContain('Table — Metadata verified for sample')
    expect(wrapper.text()).toContain('View — Unavailable in sample')
    expect(saveCatalogOperation).not.toHaveBeenCalled()
  })

  it('uses the compact single-domain tree with only permitted choices and parent relationships', async () => {
    // A directory entry must not grant catalog ownership assignment authority.
    const snapshot = listing()
    snapshot.domains = [
      { id: 1, name: 'Operations' },
      { id: 2, name: 'Finance' },
      { id: 3, name: 'Reporting' },
    ]
    vi.mocked(catalogSnapshot).mockResolvedValue(snapshot)
    vi.mocked(listDomains).mockResolvedValue([
      {
        id: 1,
        name: 'Operations',
        parent_domain_id: null,
        description: '',
        functional_owner_id: 7,
        icon: null,
      },
      {
        id: 2,
        name: 'Finance',
        parent_domain_id: 1,
        description: '',
        functional_owner_id: 7,
        icon: null,
      },
      {
        id: 3,
        name: 'Reporting',
        parent_domain_id: 2,
        description: '',
        functional_owner_id: 7,
        icon: null,
      },
      {
        id: 4,
        name: 'Restricted',
        parent_domain_id: 1,
        description: '',
        functional_owner_id: 7,
        icon: null,
      },
    ])
    const wrapper = setup()
    await flushPromises()
    const picker = wrapper.getComponent({ name: 'AppSelect' })
    expect(picker.props()).toMatchObject({ mode: 'tree', size: 'compact', modelValue: '' })
    expect(picker.props('options')).toEqual([
      { value: 'enterprise_shared', label: 'Enterprise shared' },
      { value: 'unassigned', label: 'Unassigned' },
      { value: '1', label: 'Operations', parentValue: undefined },
      { value: '2', label: 'Finance', parentValue: '1' },
      { value: '3', label: 'Reporting', parentValue: '2' },
    ])
    picker.vm.$emit('update:modelValue', '2')
    await flushPromises()
    picker.vm.$emit('update:modelValue', '3')
    await wrapper
      .get('input[placeholder="e.g. Exclude development catalogs"]')
      .setValue('Reporting ownership')
    await wrapper.get('input[placeholder="e.g. dev_*"]').setValue('reporting_*')
    await wrapper.get('form').trigger('submit')
    await flushPromises()
    await button(wrapper, 'Validate staged rules').trigger('click')
    await flushPromises()
    expect(validateCatalogSnapshot).toHaveBeenLastCalledWith(
      42,
      2,
      expect.objectContaining({
        restore: expect.objectContaining({
          domain_rules: [expect.objectContaining({ action: 'domain', domain_id: 3 })],
        }),
      }),
    )
  })

  it('retries a failed hierarchy lookup without losing the staged rule inputs', async () => {
    // A transient directory failure must not force the user to re-enter the mapping rule.
    vi.mocked(listDomains).mockRejectedValueOnce(new Error('Unavailable'))
    const wrapper = setup()
    await flushPromises()
    await wrapper
      .get('input[placeholder="e.g. Exclude development catalogs"]')
      .setValue('Keep this rule')
    expect(wrapper.getComponent({ name: 'AppSelect' }).props('disabled')).toBe(true)
    expect(wrapper.text()).toContain('Unable to load the Data Domain hierarchy')
    await button(wrapper, 'Retry domain hierarchy').trigger('click')
    await flushPromises()
    expect(wrapper.getComponent({ name: 'AppSelect' }).props('disabled')).toBe(false)
    expect(
      wrapper.get('input[placeholder="e.g. Exclude development catalogs"]').element,
    ).toHaveProperty('value', 'Keep this rule')
  })

  it('retains catalog search and clears bulk selection when shared keyboard navigation opens Rules', async () => {
    // Reviewing mappings retains search while clearing context-specific bulk selection, as before.
    const wrapper = setup()
    await flushPromises()
    const search = wrapper.get('input[aria-label="Search catalogs"]')
    await search.setValue('catalog_0')
    const selected = wrapper.get('tbody input[type="checkbox"]')
    await selected.setValue(true)
    const tab = wrapper.get('#catalog-worklist-catalogs-tab')
    await tab.trigger('keydown', { key: 'ArrowRight', altKey: true })
    expect(tab.attributes('aria-selected')).toBe('true')
    await tab.trigger('keydown', { key: 'ArrowRight' })
    await flushPromises()
    expect(wrapper.get('#catalog-worklist-rules-tab').attributes('aria-selected')).toBe('true')
    expect(wrapper.get('[role="tabpanel"]').attributes('aria-labelledby')).toBe(
      'catalog-worklist-rules-tab',
    )
    await wrapper.get('#catalog-worklist-rules-tab').trigger('keydown', { key: 'Home' })
    await flushPromises()
    expect(
      (wrapper.get('input[aria-label="Search catalogs"]').element as HTMLInputElement).value,
    ).toBe('catalog_0')
    expect((wrapper.get('tbody input[type="checkbox"]').element as HTMLInputElement).checked).toBe(
      false,
    )
    expect(saveCatalogOperation).not.toHaveBeenCalled()
  })
  it('starts an empty legacy policy in Needs review without saving or changing published behavior', async () => {
    const saved = listing()
    saved.policy = { ...policy, catalog_review_enabled: false, default_scan_action: 'include' }
    saved.enabled = false
    saved.items = saved.items.map((item) => ({
      ...item,
      state: 'included',
      decision: { ...item.decision, eligible: true, pending: false, conflict: false },
    }))
    saved.counts = {
      all: 32,
      needs_review: 0,
      included: 32,
      excluded: 0,
      conflicts: 0,
      resolved: 32,
    }
    vi.mocked(catalogSnapshot).mockResolvedValue(saved)
    const wrapper = setup()
    await flushPromises()
    expect(button(wrapper, 'Needs review').text()).toBe('Needs review 32')
    expect(button(wrapper, 'Included').text()).toBe('Included 0')
    expect(wrapper.get('progress').attributes('value')).toBe('0')
    expect(wrapper.findAll('tbody input[type="checkbox"]')).toHaveLength(15)
    expect(wrapper.text()).toContain('Published behavior stays unchanged')
    expect(wrapper.text()).not.toContain('Stage conversion to catalog review')
    expect(saveCatalogOperation).not.toHaveBeenCalled()
    expect(saved.policy.catalog_review_enabled).toBe(false)
    expect(saved.policy.default_scan_action).toBe('include')
    await wrapper.setProps({ discovering: true })
    await wrapper.setProps({ discovering: false })
    await wrapper.vm.prepareInventory()
    await flushPromises()
    expect(button(wrapper, 'Needs review').text()).toBe('Needs review 32')
    expect(button(wrapper, 'Included').text()).toBe('Included 0')
    expect(saveCatalogOperation).not.toHaveBeenCalled()
  })

  it('offers opt-in conversion for pre-review policies without exposing the retired editor', async () => {
    const saved = listing()
    saved.policy = {
      ...policy,
      catalog_review_enabled: false,
      default_scan_action: 'include',
      scope_rules: [
        {
          id: 101,
          name: 'Retained rule',
          logical_key: '12345678-1234-1234-1234-123456789012',
          kind: 'catalog',
          match: 'exact',
          pattern: 'catalog_00',
          action: 'include',
          enabled: true,
        },
      ],
    }
    saved.enabled = false
    vi.mocked(catalogSnapshot).mockResolvedValue(saved)
    const wrapper = setup()
    await flushPromises()
    expect(button(wrapper, 'Stage conversion to catalog review').exists()).toBe(true)
    expect(wrapper.text()).not.toContain('Manage legacy advanced rules')
    expect(wrapper.text()).not.toContain('Unpublished local changes.')
    expect(saveCatalogOperation).not.toHaveBeenCalled()
  })
  it('stages existing Regex-rule removals for review and keeps them removed after discovery refresh', async () => {
    const saved = listing()
    saved.policy = {
      ...policy,
      scope_rules: [
        {
          id: 101,
          name: 'Old Regex inclusion',
          kind: 'catalog',
          match: 'regex',
          pattern: '^catalog_.*',
          action: 'include',
          logical_key: '12345678-1234-1234-1234-123456789012',
        },
      ],
      domain_rules: [
        {
          id: 102,
          name: 'Old Regex inclusion',
          kind: 'catalog',
          match: 'regex',
          pattern: '^catalog_.*',
          action: 'unassigned',
          logical_key: '12345678-1234-1234-1234-123456789012',
        },
      ],
    }
    vi.mocked(catalogSnapshot).mockResolvedValue(saved)
    vi.mocked(saveCatalogOperation).mockResolvedValueOnce({
      policy: { ...policy, scope_rules: [], domain_rules: [], revision: 8 },
      previous: editablePolicy(saved.policy),
      impact: {
        revision: 8,
        matching: 0,
        newly_resolved: 0,
        already_resolved: 0,
        conflicts: 0,
        blocked: 0,
        leaving_assets: 0,
        domain_changes: 0,
        items: [],
        offset: 0,
        limit: 10,
      },
    })
    const wrapper = setup()
    await flushPromises()
    expect(wrapper.text()).toContain('Existing Regex rules were removed from this working copy')
    expect(wrapper.text()).toContain('Unpublished local changes')
    expect(
      wrapper
        .findAll('.simplified-rule-form option')
        .some((option) => option.attributes('value') === 'regex'),
    ).toBe(false)
    expect(saveCatalogOperation).not.toHaveBeenCalled()
    await wrapper.setProps({ discovering: true })
    await wrapper.setProps({ discovering: false })
    await wrapper.vm.prepareInventory()
    await flushPromises()
    await button(wrapper, 'Rules').trigger('click')
    expect(wrapper.text()).not.toContain('Old Regex inclusion')
    expect(await wrapper.vm.prepareReview()).toBe(true)
    expect(saveCatalogOperation).toHaveBeenCalledWith(
      42,
      2,
      expect.objectContaining({
        restore: expect.objectContaining({ scope_rules: [], domain_rules: [] }),
      }),
    )
    expect(saved.policy.scope_rules[0].match).toBe('regex')
  })

  it('loads once, then filters, searches and paginates without network requests', async () => {
    const wrapper = setup()
    await flushPromises()
    expect(wrapper.findAll('tbody input[type=checkbox]')).toHaveLength(15)
    await button(wrapper, 'Next').trigger('click')
    expect(wrapper.findAll('tbody input[type=checkbox]')).toHaveLength(14)
    await button(wrapper, 'All').trigger('click')
    await wrapper.get('input[type=search]').setValue('catalog_31')
    expect(wrapper.findAll('tbody tr')).toHaveLength(1)
    expect(wrapper.text()).toContain('catalog_31')
    expect(catalogSnapshot).toHaveBeenCalledTimes(1)
    expect(saveCatalogOperation).not.toHaveBeenCalled()
    expect(validateCatalogSnapshot).not.toHaveBeenCalled()
  })

  it.each(['Included', 'Excluded', 'Conflicts', 'All'])(
    'makes %s a read-only overview and clears selection',
    async (category) => {
      const wrapper = setup()
      await flushPromises()
      await wrapper.get('input[aria-label="Select catalog catalog_00"]').setValue(true)
      expect(wrapper.find('[aria-label="Selected catalog actions"]').exists()).toBe(true)
      await button(wrapper, category).trigger('click')
      expect(wrapper.find('input[type=checkbox]').exists()).toBe(false)
      expect(wrapper.find('[aria-label="Selected catalog actions"]').exists()).toBe(false)
      expect(wrapper.find('form').exists()).toBe(false)
      expect(wrapper.text()).toContain('Read-only overview')
      await button(wrapper, 'Needs review').trigger('click')
      expect(wrapper.findAll('input[type=checkbox]:checked')).toHaveLength(0)
      expect(wrapper.find('form').exists()).toBe(true)
      expect(catalogSnapshot).toHaveBeenCalledTimes(1)
    },
  )

  it('stages an exact bulk exclusion and Undo without writes, then saves one complete batch at review', async () => {
    // Both names remain one logical rule, and transient browsing never saves the draft.
    const wrapper = setup()
    await flushPromises()
    await wrapper.get('input[aria-label="Select catalog catalog_00"]').setValue(true)
    await wrapper.get('input[aria-label="Select catalog catalog_01"]').setValue(true)
    await stageExclusion(wrapper)
    expect(wrapper.find('input[aria-label="Select catalog catalog_00"]').exists()).toBe(false)
    expect(saveCatalogOperation).not.toHaveBeenCalled()
    expect(validateCatalogSnapshot).not.toHaveBeenCalled()
    await button(wrapper, 'Undo').trigger('click')
    expect(wrapper.find('input[aria-label="Select catalog catalog_00"]').exists()).toBe(true)
    await wrapper.get('input[aria-label="Select catalog catalog_00"]').setValue(true)
    await stageExclusion(wrapper)
    vi.mocked(saveCatalogOperation).mockImplementation(async (_source, _policy, request) => ({
      policy: { ...policy, ...request.restore, scope_rules: [], domain_rules: [], revision: 8 },
      previous: editablePolicy(policy),
      impact: {
        revision: 8,
        matching: 1,
        newly_resolved: 1,
        already_resolved: 0,
        conflicts: 0,
        blocked: 0,
        leaving_assets: 0,
        domain_changes: 0,
        items: [],
        offset: 0,
        limit: 10,
      },
    }))
    expect(await wrapper.vm.prepareReview()).toBe(true)
    expect(saveCatalogOperation).toHaveBeenCalledTimes(1)
    expect(saveCatalogOperation).toHaveBeenCalledWith(
      42,
      2,
      expect.objectContaining({
        operation: 'restore',
        revision: 7,
        request_id: expect.any(String),
        restore: expect.objectContaining({
          scope_rules: [expect.objectContaining({ action: 'exclude', pattern: 'catalog_00' })],
        }),
      }),
    )
  })

  it('preserves the batch and retry identifier after an unacknowledged review save', async () => {
    const wrapper = setup()
    await flushPromises()
    await wrapper.get('input[aria-label="Select catalog catalog_00"]').setValue(true)
    await stageExclusion(wrapper)
    vi.mocked(saveCatalogOperation).mockRejectedValue(new Error('Network disconnected'))
    expect(await wrapper.vm.prepareReview()).toBe(false)
    const first = vi.mocked(saveCatalogOperation).mock.calls[0][2]
    expect(wrapper.text()).toContain('Network disconnected')
    expect(await wrapper.vm.prepareReview()).toBe(false)
    expect(vi.mocked(saveCatalogOperation).mock.calls[1][2]).toEqual(first)
  })

  it('keeps staged work and explains authoritative conflicts at review', async () => {
    const wrapper = setup()
    await flushPromises()
    await wrapper.get('input[aria-label="Select catalog catalog_00"]').setValue(true)
    await stageExclusion(wrapper)
    vi.mocked(saveCatalogOperation).mockRejectedValue(
      new ApiError('Catalog rules conflict', 409, {
        issues: [
          {
            code: 'uncertain_overlap',
            blocking: true,
            message: 'Cannot verify these patterns.',
            rules: [],
          },
        ],
      }),
    )
    expect(await wrapper.vm.prepareReview()).toBe(false)
    expect(wrapper.text()).toContain('Cannot verify overlap')
    expect(wrapper.text()).toContain('Unpublished local changes')
  })

  it('retains staged changes when discovery refreshes the inventory', async () => {
    const wrapper = setup()
    await flushPromises()
    await wrapper.get('input[aria-label="Select catalog catalog_00"]').setValue(true)
    await stageExclusion(wrapper)
    await wrapper.setProps({ discovering: true })
    await wrapper.setProps({ discovering: false })
    await wrapper.vm.prepareInventory()
    await flushPromises()
    expect(catalogSnapshot).toHaveBeenCalledTimes(2)
    expect(wrapper.find('input[aria-label="Select catalog catalog_00"]').exists()).toBe(false)
    expect(wrapper.text()).toContain('Unpublished local changes')
  })

  it('requires a successful inventory retry before publishing a retained local draft', async () => {
    const wrapper = setup()
    await flushPromises()
    await wrapper.get('input[aria-label="Select catalog catalog_00"]').setValue(true)
    await stageExclusion(wrapper)
    vi.mocked(catalogSnapshot).mockRejectedValueOnce(new Error('Inventory unavailable'))
    await wrapper.setProps({ discovering: true })
    await wrapper.setProps({ discovering: false })
    await expect(wrapper.vm.prepareInventory()).rejects.toThrow('Unable to prepare')
    expect(wrapper.vm.canReview).toBe(false)
    expect(await wrapper.vm.prepareReview()).toBe(false)
    expect(saveCatalogOperation).not.toHaveBeenCalled()
    expect(wrapper.text()).toContain('Unpublished local changes')
    await wrapper.vm.prepareInventory()
    expect(wrapper.vm.canReview).toBe(true)
    expect(wrapper.text()).toContain('Unpublished local changes')
  })

  it('preserves selected catalogs, search and unfinished rule form values through discovery retries', async () => {
    const wrapper = setup()
    await flushPromises()
    await wrapper.get('input[aria-label="Select catalog catalog_00"]').setValue(true)
    await wrapper.get('input[type=search]').setValue('catalog_0')
    await wrapper.get('input[aria-label="Select catalog catalog_00"]').setValue(true)
    await wrapper
      .get('input[placeholder="e.g. Exclude development catalogs"]')
      .setValue('Working rule')
    await wrapper.get('input[placeholder="e.g. dev_*"]').setValue('catalog_0*')
    wrapper.getComponent({ name: 'AppSelect' }).vm.$emit('update:modelValue', '2')
    await flushPromises()
    for (let attempt = 0; attempt < 2; attempt++) {
      await wrapper.setProps({ discovering: true })
      await wrapper.setProps({ discovering: false })
      await wrapper.vm.prepareInventory()
      await flushPromises()
    }
    expect(
      wrapper.get<HTMLInputElement>('input[aria-label="Select catalog catalog_00"]').element
        .checked,
    ).toBe(true)
    expect(wrapper.get<HTMLInputElement>('input[type=search]').element.value).toBe('catalog_0')
    expect(
      wrapper.get<HTMLInputElement>('input[placeholder="e.g. Exclude development catalogs"]')
        .element.value,
    ).toBe('Working rule')
    expect(wrapper.get<HTMLInputElement>('input[placeholder="e.g. dev_*"]').element.value).toBe(
      'catalog_0*',
    )
    expect(wrapper.getComponent({ name: 'AppSelect' }).props('modelValue')).toBe('2')
    expect(saveCatalogOperation).not.toHaveBeenCalled()
  })

  it.each([
    ['a catalog', 'Select catalog catalog_00'],
    ['the visible page', 'Select visible page'],
  ])('discards unfinished rule text only once when selecting %s', async (_, label) => {
    const wrapper = setup()
    await flushPromises()
    const expression = wrapper.get<HTMLInputElement>('input[placeholder="e.g. dev_*"]')
    const selection = wrapper.get<HTMLInputElement>(`input[aria-label="${label}"]`)
    await wrapper.get('.simplified-rule-form select').setValue('glob')
    await expression.setValue('dev_*')

    await selection.setValue(true)
    expect(unsavedDecision.value).not.toBeNull()
    resolveUnsavedDecision(false)
    await flushPromises()
    expect(selection.element.checked).toBe(false)
    expect(expression.element.value).toBe('dev_*')

    await selection.setValue(true)
    resolveUnsavedDecision(true)
    await flushPromises()
    expect(selection.element.checked).toBe(true)
    expect(expression.element.value).toBe('')
    await button(wrapper, 'Include & assign domain').trigger('click')
    await flushPromises()
    expect(unsavedDecision.value).toBeNull()
    expect(expression.element.value).toContain('catalog_00')
  })

  it('does not silently discard unfinished rule text when reviewing', async () => {
    const wrapper = setup()
    await flushPromises()
    await wrapper
      .get('input[placeholder="e.g. Exclude development catalogs"]')
      .setValue('Unfinished')
    const review = wrapper.vm.prepareReview()
    await flushPromises()
    resolveUnsavedDecision(false)
    expect(await review).toBe(false)
    expect(saveCatalogOperation).not.toHaveBeenCalled()
    expect(
      wrapper.get<HTMLInputElement>('input[placeholder="e.g. Exclude development catalogs"]')
        .element.value,
    ).toBe('Unfinished')
  })

  it.each(['removed', 'included'])(
    'reconciles a selected catalog that is now %s without dropping other choices',
    async (outcome) => {
      const wrapper = setup()
      await flushPromises()
      await wrapper.get('input[aria-label="Select catalog catalog_00"]').setValue(true)
      await wrapper.get('input[aria-label="Select catalog catalog_01"]').setValue(true)
      const refreshed = listing()
      if (outcome === 'removed') refreshed.items.shift()
      else refreshed.items[0].state = 'included'
      vi.mocked(catalogSnapshot).mockResolvedValueOnce(refreshed)
      await wrapper.setProps({ discovering: true })
      await wrapper.setProps({ discovering: false })
      await wrapper.vm.prepareInventory()
      await flushPromises()
      expect(wrapper.find('input[aria-label="Select catalog catalog_00"]').exists()).toBe(false)
      expect(
        wrapper.get<HTMLInputElement>('input[aria-label="Select catalog catalog_01"]').element
          .checked,
      ).toBe(true)
      expect(wrapper.text()).toContain(
        'Catalogs no longer available for review were removed from the selection.',
      )
    },
  )

  it('stages pattern input without autosaving and explicitly validates the whole candidate read-only', async () => {
    const wrapper = setup()
    await flushPromises()
    await wrapper.get('input[placeholder="e.g. Exclude development catalogs"]').setValue('Finance')
    await wrapper.get('input[placeholder="e.g. dev_*"]').setValue('catalog_0*')
    wrapper.getComponent({ name: 'AppSelect' }).vm.$emit('update:modelValue', 'unassigned')
    await flushPromises()
    await wrapper.get('form').trigger('submit')
    await flushPromises()
    expect(saveCatalogOperation).not.toHaveBeenCalled()
    expect(validateCatalogSnapshot).not.toHaveBeenCalled()
    await button(wrapper, 'Validate staged rules').trigger('click')
    await flushPromises()
    expect(validateCatalogSnapshot).toHaveBeenCalledWith(
      42,
      2,
      expect.objectContaining({
        revision: 7,
        operation: 'restore',
        restore: expect.objectContaining({
          scope_rules: [expect.objectContaining({ action: 'include', pattern: 'catalog_0*' })],
          domain_rules: [expect.objectContaining({ action: 'unassigned', pattern: 'catalog_0*' })],
        }),
      }),
    )
    expect(saveCatalogOperation).not.toHaveBeenCalled()
    expect(wrapper.text()).toContain('Nothing has been saved or published.')
  })

  it('does not refetch the inventory when the parent acknowledges the same policy identity', async () => {
    const wrapper = setup()
    await flushPromises()
    await wrapper.setProps({ record: { ...policy } })
    await flushPromises()
    expect(catalogSnapshot).toHaveBeenCalledTimes(1)
  })
})
