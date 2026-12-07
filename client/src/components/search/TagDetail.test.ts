import { chooseDomainOptions } from '../../testUtils'
import * as classifications from '../../services/classifications'
vi.mock('../../services/classifications', async (original) => ({
  ...(await original<typeof import('../../services/classifications')>()),
  // Page fixtures return server decisions; components never synthesize inherited levels.
  getEffectiveClassifications: vi.fn(
    async (targets: import('../../services/classifications').TargetReference[]) =>
      targets.map((target) => ({
        ...target,
        direct_classification: null,
        direct_assignment_id: null,
        effective_classification: { code: 'UNCLASSIFIED', rank: null },
        is_inherited: false,
        inherited_from: [],
      })),
  ),
  getPropagationSummary: vi.fn(
    async (target: import('../../services/classifications').TargetReference) => ({
      ...target,
      classification: { code: 'UNCLASSIFIED', rank: null },
      total: 0,
      counts_by_type: {},
    }),
  ),
}))
import { flushPromises, mount } from '@vue/test-utils'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import SearchResultsPage from './SearchResultsPage.vue'
import * as search from '../../services/catalogueSearch'
import * as tags from '../../services/tags'
import { ApiError, type User } from '../../services/auth'
import type { SearchResponse } from '../../services/search'
vi.mock('../../services/domains', async (original) => ({
  ...(await original<typeof import('../../services/domains')>()),
  listDomains: vi.fn(async () => []),
}))

vi.mock('../../services/catalogueSearch', async (original) => ({
  ...(await original<typeof import('../../services/catalogueSearch')>()),
  searchMarketplace: vi.fn(),
}))
vi.mock('../../services/tags', async (original) => ({
  ...(await original<typeof import('../../services/tags')>()),
  getTag: vi.fn(),
}))
const user: User = {
  id: 1,
  username: 'reader',
  firstname: 'Sam',
  lastname: 'Reader',
  email: 'sam@example.test',
  role: 'guest',
  is_disabled: false,
  roles_and_responsibilities: [],
}
const tag: tags.Tag = {
  id: 12,
  name: 'GDPR',
  slug: 'gdpr',
  description: 'Data protection and privacy compliance',
  color: '#dceee3',
  is_active: true,
  created_at: '2026-10-24',
  updated_at: '2026-10-24',
}
const data: SearchResponse = {
  query: '',
  total: 6,
  counts: {
    data_assets: 1,
    data_products: 1,
    business_terms: 1,
    critical_data_elements: 1,
    use_cases: 1,
    glossaries: 1,
    domains: 0,
    users: 0,
  },
  results: [
    'data_asset',
    'data_product',
    'business_term',
    'critical_data_element',
    'use_case',
    'glossary',
  ].map((kind, index) => ({
    entity_type: kind as search.SearchEntityType,
    id: index + 1,
    title: `${kind} title`,
    description: 'Privacy metadata',
    domain_id: 7,
    domain_name: 'Customer',
    source_system_id: kind === 'data_asset' ? 9 : null,
    source_system_name: kind === 'data_asset' ? 'CRM' : null,
    updated_at: '2026-10-24T12:00:00',
    status: 'active',
  })),
  facets: {
    domains: [{ id: 7, label: 'Customer', count: 6 }],
    source_systems: [{ id: 9, label: 'CRM', count: 1 }],
    owners: [{ id: 1, label: 'Sam Reader', count: 4 }],
    statuses: [],
  },
}
const wrappers: ReturnType<typeof mount>[] = []
function render() {
  // Tag mode retains the existing shared search screen and generated response contract.
  const wrapper = mount(SearchResultsPage, { props: { currentUser: user, tagId: 12 } })
  wrappers.push(wrapper)
  return wrapper
}
beforeEach(() => {
  // Each reader starts with a fresh Tag route and an authoritative server projection.
  window.history.replaceState(null, '', '/#tags/12')
  vi.mocked(tags.getTag).mockResolvedValue(tag)
  vi.mocked(search.searchMarketplace).mockResolvedValue(structuredClone(data))
})
afterEach(() => {
  // Release route listeners so another catalogue screen cannot inherit this reader state.
  wrappers.splice(0).forEach((wrapper) => wrapper.unmount())
  vi.clearAllMocks()
})

describe('Tag discovery using Search Results', () => {
  it('shows metadata, accessible totals and all six grouped result types', async () => {
    // Expose only the six supported assignment categories and their server counts.
    const wrapper = render()
    expect(wrapper.text()).not.toContain('All (0)')
    await flushPromises()
    expect(wrapper.find('h1').text()).toBe('GDPR')
    // Tag metadata stays together inside the full-width gradient and integrated catalogue trail.
    const hero = wrapper.get('.entity-hero--bleed')
    expect(hero.attributes('data-hero-family')).toBe('tag')
    expect(hero.attributes('data-hero-size')).toBe('compact')
    expect(hero.attributes('data-entity-emphasis')).toBe('detail')
    expect(hero.find('.app-breadcrumb--overlay').exists()).toBe(true)
    expect(hero.find('.tag-detail-classification.classification-card--compact').exists()).toBe(true)
    expect(hero.get('.tag-detail-back').attributes('href')).toBe('#search')
    expect(hero.get('.marketplace-status-badge--success').text()).toBe('Active')
    expect(hero.text()).toContain(tag.description)
    expect(wrapper.get('nav[aria-label="Breadcrumb"] a[href="#tags"]').text()).toBe('Tags')
    expect(wrapper.text()).toContain('Active')
    expect(wrapper.text()).toContain('6 tagged items across Marketplace')
    expect(wrapper.findAll('.search-content-tab')).toHaveLength(7)
    expect(wrapper.findAll('.search-result-section, .compact-result-card')).toHaveLength(6)
    expect(search.searchMarketplace).toHaveBeenCalledWith(
      expect.objectContaining({ tagId: 12, query: '' }),
      expect.any(Function),
    )
  })
  it('retains inactive metadata and existing assigned results', async () => {
    // Deactivation preserves the discoverability of historical assignments.
    vi.mocked(tags.getTag).mockResolvedValue({ ...tag, is_active: false })
    const wrapper = render()
    await flushPromises()
    expect(wrapper.text()).toContain('Inactive')
    expect(wrapper.text()).toContain('data_asset title')
  })
  it('changes tabs and pages using the stable tag route', async () => {
    // Paging changes the optional browsing scope without losing the Tag identity.
    const wrapper = render()
    await flushPromises()
    vi.mocked(search.searchMarketplace).mockResolvedValue({ ...data, total: 42 })
    await wrapper.findAll('.search-content-tab')[1].trigger('click')
    await flushPromises()
    expect(window.location.hash).toBe('#tags/12?type=data-assets')
    await wrapper.get('[aria-label="Next page"]').trigger('click')
    await flushPromises()
    expect(search.searchMarketplace).toHaveBeenLastCalledWith(
      expect.objectContaining({ tagId: 12, entityType: 'data_asset', offset: 20, limit: 20 }),
      expect.any(Function),
    )
  })
  it('preserves domain context for Asset tabs and clears only optional filters', async () => {
    // Asset discovery can retain the Source System's established Data Domain scope.
    window.history.replaceState(null, '', '/#tags/12?domain_ids=7')
    const wrapper = render()
    await flushPromises()
    await wrapper.findAll('.search-content-tab')[1].trigger('click')
    await flushPromises()
    expect(search.searchMarketplace).toHaveBeenLastCalledWith(
      expect.objectContaining({ domainIds: [7], entityType: 'data_asset' }),
      expect.any(Function),
    )
    await wrapper.get('.marketplace-filter-panel__heading button').trigger('click')
    await flushPromises()
    expect(window.location.hash).toBe('#tags/12')
    expect(search.searchMarketplace).toHaveBeenLastCalledWith(
      expect.objectContaining({ tagId: 12, domainIds: [] }),
      expect.any(Function),
    )
  })
  it('applies content, source, owner and domain filters through the shared sidebar', async () => {
    // Every shared filter must reach the server rather than filtering already-paged rows.
    const wrapper = render()
    await flushPromises()
    await chooseDomainOptions(wrapper, 'search-domain', ['Customer'])
    for (const selector of [
      '.search-content-types input[value="data_asset"]',
      '.search-filters input[value="9"]',
      '.search-filters input[value="1"]',
    ]) {
      await wrapper.get(selector).setValue(true)
      await flushPromises()
    }
    expect(search.searchMarketplace).toHaveBeenLastCalledWith(
      expect.objectContaining({
        contentTypes: ['data_asset'],
        domainIds: [7],
        sourceSystemIds: [9],
        ownerIds: [1],
      }),
      expect.any(Function),
    )
  })
  it('opens View all and existing entity detail destinations', async () => {
    // Discovery links use the existing catalogue destinations for each metadata entity.
    const wrapper = render()
    await flushPromises()
    expect(wrapper.get('.universal-result-title').attributes('href')).toBe('#assets/1')
    await wrapper.get('.universal-result-title').trigger('click')
    expect(wrapper.emitted('navigate')).toEqual([['assets/1']])
    await wrapper.get('.search-result-section .view-all-link').trigger('click')
    await flushPromises()
    expect(window.location.hash).toBe('#tags/12?type=data-assets')
  })
  it.each([false, true])('shows appropriate empty state with filters=%s', async (filtered) => {
    // Distinguish a new catalogue label from a filter that excludes all readable items.
    if (filtered) window.history.replaceState(null, '', '/#tags/12?domain_ids=7')
    vi.mocked(search.searchMarketplace).mockResolvedValue({
      ...data,
      total: 0,
      results: [],
      counts: {
        ...data.counts,
        data_assets: 0,
        data_products: 0,
        critical_data_elements: 0,
        business_terms: 0,
        use_cases: 0,
        glossaries: 0,
      },
    })
    const wrapper = render()
    await flushPromises()
    expect(wrapper.text()).toContain(
      filtered
        ? 'No matching items. Try adjusting your filters.'
        : 'No accessible items are associated with this tag.',
    )
  })
  it('handles missing tags without returning catalogue information', async () => {
    // A removed definition must not leave previously rendered catalogue information behind.
    vi.mocked(tags.getTag).mockRejectedValue(new ApiError('Tag not found', 404))
    const wrapper = render()
    await flushPromises()
    expect(wrapper.find('h1').text()).toBe('Tag not found')
    expect(search.searchMarketplace).not.toHaveBeenCalled()
  })
  it('retries failed result reads and reuses already fetched metadata', async () => {
    // A transient result failure should recover without reloading an unchanged definition.
    vi.mocked(search.searchMarketplace).mockRejectedValueOnce(new Error('Unavailable'))
    const wrapper = render()
    await flushPromises()
    expect(wrapper.get('[role="alert"]').text()).toContain('Unavailable')
    await wrapper.get('[role="alert"] button').trigger('click')
    await flushPromises()
    expect(wrapper.text()).toContain('6 tagged items')
    expect(tags.getTag).toHaveBeenCalledTimes(1)
  })
})

it('uses the CDE tab, shared metadata rows and existing detail navigation', async () => {
  // CDE results use the same permanent Tag scope and route mapping as ordinary search.
  const wrapper = render()
  await flushPromises()
  const tab = wrapper
    .findAll('.search-content-tab')
    .find((button) => button.text().startsWith('Critical data elements'))!
  await tab.trigger('click')
  await flushPromises()
  expect(search.searchMarketplace).toHaveBeenLastCalledWith(
    expect.objectContaining({ tagId: 12, entityType: 'critical_data_element' }),
    expect.any(Function),
  )
  expect(window.location.hash).toBe('#tags/12?type=critical-data-elements')
  expect(wrapper.find('a[href="#critical-data-elements/4"]').exists()).toBe(true)
})

it('batch-loads confidentiality only for the Tag and its three supported result kinds', async () => {
  // Terms, Use Cases and Glossaries keep their existing metadata with no invented classification support.
  const wrapper = render()
  await flushPromises()
  expect(classifications.getEffectiveClassifications).toHaveBeenLastCalledWith(
    [
      { target_type: 'TAG', target_id: 12 },
      { target_type: 'DATA_ASSET', target_id: 1 },
      { target_type: 'DATA_PRODUCT', target_id: 2 },
      { target_type: 'CRITICAL_DATA_ELEMENT', target_id: 4 },
    ],
    expect.any(AbortSignal),
  )
  expect(wrapper.findAll('.search-result-badges [data-classification]')).toHaveLength(3)
  expect(wrapper.find('[aria-label="Current classification propagation"]').exists()).toBe(false)
  expect(wrapper.text()).not.toContain('Manage classification')
})

it('shows backend propagation totals to administrators independently of search filters', async () => {
  // Current reachability and proposed changes are distinct server contracts, never result-page arithmetic.
  vi.mocked(classifications.getPropagationSummary).mockResolvedValueOnce({
    target_type: 'TAG',
    target_id: 12,
    classification: { code: 'CONFIDENTIAL', rank: 3 },
    total: 7,
    counts_by_type: { DATA_ASSET: 5, DATA_PRODUCT: 1, CRITICAL_DATA_ELEMENT: 1 },
  })
  const wrapper = mount(SearchResultsPage, {
    props: { currentUser: { ...user, role: 'admin' }, tagId: 12 },
  })
  wrappers.push(wrapper)
  await flushPromises()
  const impact = wrapper.get('.tag-classification-impact')
  expect(impact.classes()).not.toContain('app-container')
  expect(!!impact.element.closest('.marketplace-page-frame__content')).toBe(true)
  expect(wrapper.get('[aria-label="Current classification propagation"]').text()).toContain(
    '7 linked entities',
  )
  expect(wrapper.get('[aria-label="Current classification propagation"]').text()).toContain(
    'Data asset: 5',
  )
  expect(wrapper.find('.classification-card--compact').exists()).toBe(true)
})
