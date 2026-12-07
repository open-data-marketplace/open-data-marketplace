import { flushPromises, mount } from '@vue/test-utils'
import { afterEach, describe, expect, it, vi } from 'vitest'
import SourceLevelRulesDialog from './SourceLevelRulesDialog.vue'
import { publishedSourceRules } from '../../services/sourceScanPolicies'
import type { PublishedSourceRules } from '../../services/generated/published_source_rules'
import type { SourceSystemDetailRead } from '../../services/generated/source_system_detail_read'

vi.mock('../../services/sourceScanPolicies', () => ({ publishedSourceRules: vi.fn() }))
const source = {
  id: 13,
  name: 'Unity Catalog Robustness rehearsal01',
  application_domain_name: null,
} as SourceSystemDetailRead
const published: PublishedSourceRules = {
  policy_id: 2,
  version: 1,
  rules: [
    {
      id: 1,
      category: 'scope',
      logical_key: '10000000-0000-4000-8000-000000000001',
      name: 'Banking catalogs',
      kind: 'catalog',
      match: 'glob',
      pattern: 'banking_*',
      action: 'include',
      enabled: true,
      domain_name: null,
      filter_groups: [{ id: 7, name: 'Banking catalogs group' }],
    },
    {
      id: 1,
      category: 'domain',
      logical_key: '10000000-0000-4000-8000-000000000001',
      name: 'Banking catalogs',
      kind: 'catalog',
      match: 'glob',
      pattern: 'banking_*',
      action: 'domain',
      enabled: true,
      domain_name: 'Banking',
      filter_groups: [{ id: 7, name: 'Banking catalogs group' }],
    },
    {
      id: 2,
      category: 'scope',
      name: 'Exclude sandbox schemas',
      kind: 'schema',
      match: 'glob',
      pattern: 'sandbox_*',
      parent_identity: 'unity_catalog://demo/banking_prod',
      action: 'exclude',
      enabled: false,
      domain_name: null,
      filter_groups: [],
    },
  ],
}
const wrappers: ReturnType<typeof mount>[] = []
function render() {
  // Mount the real shared dialog so closing and loading use the same component contract.
  const wrapper = mount(SourceLevelRulesDialog, {
    props: { source, creatableRuleKeys: ['10000000-0000-4000-8000-000000000001'] },
    attachTo: document.body,
  })
  wrappers.push(wrapper)
  return wrapper
}
afterEach(() => {
  wrappers.splice(0).forEach((wrapper) => wrapper.unmount())
  vi.resetAllMocks()
})
describe('Source-level rules', () => {
  it('combines linked inclusion and assignment into one searchable logical row', async () => {
    // Scope and assignment share one logical identity; counts, search and group links follow that identity.
    vi.mocked(publishedSourceRules).mockResolvedValue(published)
    const wrapper = render()
    expect(wrapper.text()).toContain('Loading published rules')
    await flushPromises()
    expect(publishedSourceRules).toHaveBeenCalledWith(13)
    expect(wrapper.findAll('tbody tr')).toHaveLength(2)
    expect(wrapper.text()).toContain('Source Application Domain: Not assigned')
    expect(
      wrapper.findAll(
        'a[href="#admin/technical-metadata/source-systems/13/filter-groups?group=7"]',
      ),
    ).toHaveLength(1)
    expect(wrapper.text()).toContain('Within unity_catalog://demo/banking_prod')
    expect(wrapper.text()).toContain('Disabled')
    const search = wrapper.get('input[type="search"]')
    await search.setValue('Banking catalogs group')
    expect(wrapper.findAll('tbody tr')).toHaveLength(1)
    expect(wrapper.get('tbody').text()).toContain('Include & assign')
    await search.setValue('Assign')
    expect(wrapper.findAll('tbody tr')).toHaveLength(1)
    expect(wrapper.get('tbody').text()).toContain('Banking')
    await search.setValue('does not exist')
    expect(wrapper.get('tbody').text()).toContain('No published rules match your search.')
    expect(wrapper.text()).toContain('2 published rules · Read only')
    await wrapper.get('button[aria-label="Close Source-level rules"]').trigger('click')
    expect(wrapper.emitted('close')).toHaveLength(1)
  })
  it('does not combine unrelated rules just because their names and expressions match', async () => {
    // Only the explicit logical key establishes an inclusion/assignment connection.
    vi.mocked(publishedSourceRules).mockResolvedValue({
      ...published,
      rules: published.rules.map((rule) => ({ ...rule, logical_key: null })),
    })
    const wrapper = render()
    await flushPromises()
    expect(wrapper.findAll('tbody tr')).toHaveLength(3)
    expect(wrapper.text()).not.toContain('Include & assign')
    expect(wrapper.text()).toContain('3 published rules')
  })
  it('preserves every target of a bulk exact logical rule and one create action', async () => {
    // Bulk catalogs form one named logical decision while all expressions remain discoverable.
    const include = published.rules[0]
    const assignment = published.rules[1]
    vi.mocked(publishedSourceRules).mockResolvedValue({
      ...published,
      rules: [
        { ...assignment, id: 20, pattern: 'banking_a', match: 'exact', filter_groups: [] },
        { ...include, id: 10, pattern: 'banking_a', match: 'exact', filter_groups: [] },
        { ...include, id: 11, pattern: 'banking_b', match: 'exact', filter_groups: [] },
        { ...assignment, id: 21, pattern: 'banking_b', match: 'exact', filter_groups: [] },
      ],
    })
    const wrapper = render()
    await flushPromises()
    expect(wrapper.findAll('tbody tr')).toHaveLength(1)
    expect(wrapper.findAll('tbody code').map((code) => code.text())).toEqual([
      'banking_a',
      'banking_b',
    ])
    expect(wrapper.text()).toContain('1 published rule')
    await wrapper
      .get('button[aria-label="Create Filter Group for Banking catalogs"]')
      .trigger('click')
    expect(wrapper.emitted('create')).toEqual([[include.logical_key]])
    await wrapper.get('input[type="search"]').setValue('banking_b')
    expect(wrapper.findAll('tbody tr')).toHaveLength(1)
  })
  it('keeps disabled linked rules combined but prevents creating their group', async () => {
    // Disabling a logical rule changes its state, not the number of underlying decisions.
    vi.mocked(publishedSourceRules).mockResolvedValue({
      ...published,
      rules: published.rules
        .slice(0, 2)
        .map((rule) => ({ ...rule, enabled: false, filter_groups: [] })),
    })
    const wrapper = render()
    await flushPromises()
    expect(wrapper.findAll('tbody tr')).toHaveLength(1)
    expect(wrapper.text()).toContain('Disabled')
    expect(wrapper.find('.source-rules-create').exists()).toBe(false)
  })
  it('keeps failures distinct from an empty policy and supports retry', async () => {
    // An unavailable association response must never be presented as an unassigned team.
    vi.mocked(publishedSourceRules)
      .mockRejectedValueOnce(new Error('Rules unavailable'))
      .mockResolvedValueOnce({ policy_id: null, version: null, rules: [] })
    const wrapper = render()
    await flushPromises()
    expect(wrapper.get('[role="alert"]').text()).toContain('Rules unavailable')
    expect(wrapper.text()).not.toContain('0 published rules')
    expect(wrapper.find('table').exists()).toBe(false)
    await wrapper.get('[role="alert"] button').trigger('click')
    await flushPromises()
    expect(wrapper.text()).toContain('No source-level rules have been published.')
    expect(wrapper.findAll('.marketplace-status-badge')).toHaveLength(0)
    const buttons = wrapper.findAll('button')
    await buttons[buttons.length - 1].trigger('click')
    expect(wrapper.emitted('close')).toHaveLength(1)
  })
})
