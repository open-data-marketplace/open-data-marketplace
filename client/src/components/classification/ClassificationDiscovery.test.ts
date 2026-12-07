import { mount, flushPromises } from '@vue/test-utils'
import { afterEach, beforeEach, expect, it, vi } from 'vitest'
import ClassificationOverview from './ClassificationOverview.vue'
import ClassificationBadge from './ClassificationBadge.vue'
import SearchResultsPage from '../search/SearchResultsPage.vue'
import * as api from '../../services/classifications'
import type { ClassificationDiscoveryPage } from '../../services/generated/classification_discovery_page'
import type { User } from '../../services/auth'
vi.mock('../../services/domains', async (original) => ({
  ...(await original<typeof import('../../services/domains')>()),
  listDomains: vi.fn(async () => []),
}))
vi.mock('../../services/classifications', async (original) => ({
  ...(await original<typeof import('../../services/classifications')>()),
  getClassificationStatistics: vi.fn(),
  getClassifications: vi.fn(),
  searchClassifiedEntities: vi.fn(),
  getEffectiveClassifications: vi.fn(),
}))
const definitions = ['PUBLIC', 'INTERNAL', 'CONFIDENTIAL', 'HIGHLY_CONFIDENTIAL'].map(
  (code, index) => ({
    id: index + 1,
    code,
    name: api.classificationLabels[code],
    rank: index + 1,
    description: `Definition ${code}`,
    effective_count: code === 'CONFIDENTIAL' ? 42 : 0,
  }),
)
const user: User = {
  id: 1,
  username: 'reader',
  firstname: 'Sam',
  lastname: 'Reader',
  email: 'reader@example.test',
  role: 'guest',
  is_disabled: false,
  roles_and_responsibilities: [],
}
const response: ClassificationDiscoveryPage = {
  query: '',
  total: 42,
  counts: {
    data_assets: 37,
    data_products: 2,
    critical_data_elements: 2,
    tags: 1,
    business_terms: 0,
    domains: 0,
    use_cases: 0,
    glossaries: 0,
    users: 0,
  },
  results: ['data_asset', 'data_product', 'critical_data_element', 'tag'].map(
    (entity_type, index) => ({
      entity_type: entity_type as ClassificationDiscoveryPage['results'][number]['entity_type'],
      id: index + 1,
      title: `Classified ${entity_type}`,
      description: 'Governed catalogue content',
      domain_name: 'Customer',
      updated_at: '2026-10-24',
      effective_classification: 'CONFIDENTIAL',
      direct_classification: entity_type === 'data_asset' ? 'INTERNAL' : 'CONFIDENTIAL',
      is_inherited: entity_type === 'data_asset',
      criticality: entity_type === 'critical_data_element' ? 'HIGH' : null,
    }),
  ),
  facets: {
    domains: [{ id: 7, label: 'Customer', count: 41 }],
    source_systems: [{ id: 8, label: 'CRM', count: 37 }],
    owners: [],
    statuses: [],
    asset_types: [{ value: 'table', count: 37 }],
  },
}
const wrappers: { unmount: () => void }[] = []
function renderDetail(hash = '#classifications/confidential') {
  // The permanent definition scope and all optional filters use real route conventions.
  window.history.replaceState(null, '', hash)
  const wrapper = mount(SearchResultsPage, {
    props: { currentUser: user, classificationCode: 'confidential' },
  })
  wrappers.push(wrapper)
  return wrapper
}
beforeEach(() => {
  vi.clearAllMocks()
  vi.mocked(api.getClassificationStatistics).mockResolvedValue(definitions)
  vi.mocked(api.getClassifications).mockResolvedValue(definitions)
  vi.mocked(api.searchClassifiedEntities).mockResolvedValue(structuredClone(response))
})
afterEach(() => {
  wrappers.splice(0).forEach((wrapper) => wrapper.unmount())
})
it('shows exactly four immutable definitions with actual backend counts', async () => {
  // No count is inferred from previews and no definition mutation control is exposed.
  const wrapper = mount(ClassificationOverview)
  wrappers.push(wrapper)
  expect(wrapper.text()).toContain('Loading classifications')
  const hero = wrapper.find(
    '.classification-overview__hero.entity-hero--bleed.entity-color-surface',
  )
  expect(hero.exists()).toBe(true)
  expect(hero.find('nav[aria-label="Breadcrumb"]').exists()).toBe(true)
  expect(hero.get('.marketplace-brand-statement').text().replace(/\s+/g, ' ')).toBe(
    'Discover trusted data',
  )
  await flushPromises()
  expect(wrapper.findAll('.classification-definition')).toHaveLength(4)
  expect(wrapper.get('a[href="#classifications/confidential"]').text()).toContain(
    '42 effectively classified entities',
  )
  expect(wrapper.findAll('button')).toHaveLength(0)
})
it('renders all four supported result families, inherited origin and separate CDE criticality', async () => {
  // Reusing Search rendering must not introduce Business Term, Use Case or Glossary classifications.
  const wrapper = renderDetail()
  await flushPromises()
  expect(wrapper.get('h1').text()).toBe('Confidential')
  // Classification identity and its definition stay inside the same wide hero as other details.
  const hero = wrapper.get('.entity-hero--bleed')
  expect(hero.attributes('data-hero-family')).toBe('classification')
  expect(hero.attributes('data-entity-emphasis')).toBe('detail')
  expect(hero.attributes('data-hero-size')).toBe('compact')
  expect(hero.find('.app-breadcrumb--overlay').exists()).toBe(true)
  expect(hero.get('.tag-detail-title').text()).toContain('Confidential')
  expect(hero.text()).toContain('Definition CONFIDENTIAL')
  expect(hero.text()).toContain('42 entities effectively classified as Confidential')
  expect(hero.get('.tag-detail-back').attributes('href')).toBe('#classifications')
  expect(wrapper.text()).toContain('42 entities effectively classified as Confidential')
  expect(wrapper.findAll('.search-content-tab')).toHaveLength(5)
  expect(wrapper.findAll('.search-result-section')).toHaveLength(4)
  expect(wrapper.find('.search-result-badges > .classification-caption').exists()).toBe(false)
  expect(wrapper.text()).toContain('High')
  expect(
    wrapper.findAll('.search-result-badges [data-classification="CONFIDENTIAL"]'),
  ).toHaveLength(4)
  expect(api.getEffectiveClassifications).not.toHaveBeenCalled()
})
it('sends source, domain, origin, search and sorting to the server while preserving scope', async () => {
  // Filters never inspect or remove items from the currently rendered preview in Vue.
  const wrapper = renderDetail()
  await flushPromises()
  await wrapper.get('#classification-origin').setValue('inherited')
  await flushPromises()
  const call = vi.mocked(api.searchClassifiedEntities).mock.lastCall!
  expect(call[0]).toBe('confidential')
  expect(call[1].get('classification_origin')).toBe('inherited')
  await wrapper.get('#classification-entity-search').setValue('customer')
  await wrapper.get('form[role="search"]').trigger('submit')
  await flushPromises()
  expect(vi.mocked(api.searchClassifiedEntities).mock.lastCall![1].get('search')).toBe('customer')
  await wrapper.get('#classification-sort').setValue('name-asc')
  await flushPromises()
  expect(vi.mocked(api.searchClassifiedEntities).mock.lastCall![1].get('sort')).toBe('name-asc')
  await wrapper
    .findAll('button')
    .find((button) => button.text() === 'Clear all')!
    .trigger('click')
  await flushPromises()
  expect(window.location.hash).toContain('#classifications/confidential')
  expect(vi.mocked(api.searchClassifiedEntities).mock.lastCall![1].get('sort')).toBe('name-asc')
  expect(vi.mocked(api.searchClassifiedEntities).mock.lastCall![1].get('search')).toBe('customer')
  expect(
    vi.mocked(api.searchClassifiedEntities).mock.lastCall![1].get('classification_origin'),
  ).toBe('all')
})
it('restores direct mode, context filters and pagination from a bookmarked URL', async () => {
  // Direct views can legitimately show a higher effective badge; the server owns that distinction.
  const wrapper = renderDetail(
    '#classifications/confidential?type=data-assets&mode=direct&domain_ids=7&source_system_ids=8&page=2',
  )
  await flushPromises()
  const params = vi.mocked(api.searchClassifiedEntities).mock.lastCall![1]
  expect(params.get('mode')).toBe('direct')
  expect(params.get('entity_type')).toBe('data_asset')
  expect(params.getAll('domain_ids')).toEqual(['7'])
  expect(params.getAll('source_system_ids')).toEqual(['8'])
  expect(params.get('offset')).toBe('20')
  expect(wrapper.text()).toContain('direct assignments for Confidential')
})
it('shows empty and retryable error states without fake zero totals', async () => {
  // A failed discovery request must not masquerade as a successful unclassified catalogue.
  vi.mocked(api.searchClassifiedEntities).mockRejectedValueOnce(new Error('Discovery unavailable'))
  const wrapper = renderDetail()
  await flushPromises()
  expect(wrapper.get('[role="alert"]').text()).toContain('Discovery unavailable')
  vi.mocked(api.searchClassifiedEntities).mockResolvedValue({ ...response, total: 0, results: [] })
  await wrapper.get('[role="alert"] button').trigger('click')
  await flushPromises()
  expect(wrapper.text()).toContain('No accessible entities have this classification')
})
it('uses accessible opt-in badge links and preserves non-interactive form badges', async () => {
  // Navigation never adds a fifth Unclassified definition or bubbles into a parent entity action.
  const clicked = vi.fn()
  const wrapper = mount({
    components: { ClassificationBadge },
    template:
      '<div @click="clicked"><ClassificationBadge code="HIGHLY_CONFIDENTIAL" linked /></div>',
    setup: () => ({ clicked }),
  })
  wrappers.push(wrapper)
  expect(wrapper.get('a').attributes('href')).toBe('#classifications/highly-confidential')
  await wrapper.get('a').trigger('click')
  expect(clicked).not.toHaveBeenCalled()
  const plain = mount(ClassificationBadge, { props: { code: 'INTERNAL' } })
  wrappers.push(plain)
  expect(plain.find('a').exists()).toBe(false)
  const absent = mount(ClassificationBadge, { props: { code: 'UNCLASSIFIED', linked: true } })
  wrappers.push(absent)
  expect(absent.find('a').exists()).toBe(false)
})
