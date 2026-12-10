import { chooseSelectOption, flushAsyncViews } from '../../testUtils'
import { mount } from '@vue/test-utils'
import { defineComponent } from 'vue'
import { beforeEach, describe, expect, it, vi } from 'vitest'
import { listDomains } from '../../services/domains'
import { listBusinessTerms, listBusinessTermsForGlossary } from '../../services/businessTerms'
import { listCDEs } from '../../services/criticalDataElements'
import type { CDE } from '../../services/criticalDataElements'
import { listGlossaries } from '../../services/glossaries'
import { listTags } from '../../services/tags'
import AppSelect from '../shared/AppSelect.vue'
import DomainFilterDropdown from '../shared/DomainFilterDropdown.vue'
import FilterDropdown from '../shared/FilterDropdown.vue'
import MarketplaceSearchField from '../shared/MarketplaceSearchField.vue'
import BusinessTermsOverview from './BusinessTermsOverview.vue'

vi.mock('../../services/domains', () => ({ listDomains: vi.fn() }))
vi.mock('../../services/businessTerms', () => ({
  listBusinessTerms: vi.fn(),
  listBusinessTermsForGlossary: vi.fn(),
}))
vi.mock('../../services/criticalDataElements', () => ({ listCDEs: vi.fn() }))
vi.mock('../../services/glossaries', () => ({ listGlossaries: vi.fn() }))
vi.mock('../../services/tags', () => ({ listTags: vi.fn() }))

const domains = [
  { id: 1, name: 'Customer', description: '', functional_owner_id: 1, icon: null },
  { id: 2, name: 'Finance', description: '', functional_owner_id: 1, icon: null },
]
const glossaries = [
  {
    id: 11,
    name: 'Customer vocabulary',
    description: '',
    domain_id: 1,
    glossary_owner_id: 1,
    status: 'public' as const,
    allow_incoming_cross_glossary_relationships: false,
    allow_outgoing_cross_glossary_relationships: false,
  },
  {
    id: 12,
    name: 'Finance vocabulary',
    description: '',
    domain_id: 2,
    glossary_owner_id: 1,
    status: 'public' as const,
    allow_incoming_cross_glossary_relationships: false,
    allow_outgoing_cross_glossary_relationships: false,
  },
  {
    id: 13,
    name: 'Private vocabulary',
    description: '',
    domain_id: 1,
    glossary_owner_id: 1,
    status: 'private' as const,
    allow_incoming_cross_glossary_relationships: false,
    allow_outgoing_cross_glossary_relationships: false,
  },
]
const terms = [
  {
    id: 21,
    name: 'Customer',
    definition: 'A party receiving a service.',
    glossary_id: 11,
    parent_id: null,
    parent: null,
  },
  {
    id: 22,
    name: 'Balance',
    definition: 'An amount held in an account.',
    glossary_id: 12,
    status: 'draft' as const,
  },
  { id: 23, name: 'Secret concept', definition: 'Private definition.', glossary_id: 13 },
].map((term) => ({
  ...term,
  parent_id: null,
  parent: null,
  archived: false,
  status: term.status ?? ('published' as const),
  business_term_owner_id: 1,
  current: true,
  version: 1,
  published_revision_id: 1,
  working_revision_id: null,
  row_version: 1,
  created_at: '',
  updated_at: '',
}))

describe('BusinessTermsOverview', () => {
  it.each([
    { canCreate: true, createDisabled: false },
    { canCreate: true, createDisabled: true },
    { canCreate: false, createDisabled: false },
  ])('hosts the Collection action in the hero with catalogue authority: %o', async (authority) => {
    // Moving the action must preserve the catalogue's permission, pending state and editor entry point.
    const startCreating = vi.fn()
    const catalogue = defineComponent({
      name: 'GlossaryOverview',
      data: () => authority,
      methods: { startCreating },
      template: '<section />',
    })
    const wrapper = mount(BusinessTermsOverview, {
      props: { businessLayer: true },
      global: { stubs: { GlossaryOverview: catalogue } },
    })
    await flushAsyncViews()
    const action = wrapper.find('.business-terms-overview__hero .create-button')
    expect(action.exists()).toBe(authority.canCreate)
    if (authority.canCreate) {
      expect(action.text()).toBe('Create collection')
      expect(action.attributes('disabled') !== undefined).toBe(authority.createDisabled)
      await action.trigger('click')
      expect(startCreating).toHaveBeenCalledTimes(authority.createDisabled ? 0 : 1)
    }
    await wrapper.get('#business-layer-items-tab').trigger('click')
    expect(wrapper.find('.business-terms-overview__hero .create-button').exists()).toBe(false)
    wrapper.unmount()
  })

  it('hands the page frame to creation without remounting the Collection catalogue', async () => {
    // Creation owns the hero and body while catalogue filters stay on the same component instance.
    const catalogue = defineComponent({
      name: 'GlossaryOverview',
      emits: ['creationChange'],
      data: () => ({ search: '' }),
      template: '<section><input aria-label="Collection search" v-model="search" /></section>',
    })
    const wrapper = mount(BusinessTermsOverview, {
      props: {
        businessLayer: true,
        currentUser: {
          id: 1,
          username: 'alice',
          firstname: 'Alice',
          lastname: 'Example',
          email: 'alice@example.test',
          is_disabled: false,
          roles_and_responsibilities: [],
          role: 'admin',
        },
      },
      global: { stubs: { GlossaryOverview: catalogue } },
    })
    await flushAsyncViews()
    const child = wrapper.findComponent(catalogue)
    await wrapper.get('input[aria-label="Collection search"]').setValue('Customer')
    child.vm.$emit('creationChange', true)
    await flushAsyncViews()
    expect(wrapper.get('.business-terms-overview').attributes('data-page-frame')).toBeUndefined()
    expect(wrapper.find('.business-terms-overview__hero').exists()).toBe(false)
    expect(wrapper.find('#business-layer-collections-tab').exists()).toBe(false)
    expect(wrapper.get('#business-layer-collections').attributes('aria-labelledby')).toBeUndefined()
    expect(wrapper.findComponent(catalogue).vm).toBe(child.vm)
    child.vm.$emit('creationChange', false)
    await flushAsyncViews()
    expect(wrapper.get('.business-terms-overview').attributes('data-page-frame')).toBe('')
    expect(wrapper.get('h1').text()).toBe('Business layer')
    expect(
      (wrapper.get('input[aria-label="Collection search"]').element as HTMLInputElement).value,
    ).toBe('Customer')
    wrapper.unmount()
  })
  beforeEach(() => {
    vi.mocked(listCDEs).mockResolvedValue({ items: [], total: 0, offset: 0, limit: 100 })
    vi.mocked(listDomains).mockResolvedValue(domains)
    vi.mocked(listGlossaries).mockResolvedValue(glossaries)
    vi.mocked(listBusinessTerms).mockImplementation(async (options = {}) =>
      options.tagIds?.length ? terms.filter((term) => term.id === 21) : terms,
    )
    vi.mocked(listBusinessTermsForGlossary).mockImplementation(async (glossaryId) =>
      terms.filter((term) => term.glossary_id === glossaryId),
    )
    vi.mocked(listTags).mockResolvedValue({
      items: [
        {
          id: 51,
          name: 'Sensitive',
          slug: 'sensitive',
          is_active: true,
          created_at: '',
          updated_at: '',
        },
      ],
      total: 1,
    })
  })

  it('embeds alphabetic pages in a fixed Domain without dropping readable private terms', async () => {
    const domainTerms = Array.from({ length: 25 }, (_, index) => ({
      ...terms[0],
      id: 100 + index,
      name: `Term ${String(25 - index).padStart(2, '0')}`,
    }))
    vi.mocked(listBusinessTermsForGlossary).mockImplementation(async (glossaryId) =>
      glossaryId === 11 ? domainTerms : terms.filter((term) => term.glossary_id === glossaryId),
    )
    const wrapper = mount(BusinessTermsOverview, { props: { domainId: 1, embedded: true } })
    try {
      await flushAsyncViews()
      expect(wrapper.find('.entity-hero').exists()).toBe(false)
      expect(wrapper.findComponent(DomainFilterDropdown).exists()).toBe(false)
      expect(wrapper.text()).not.toContain('Finance vocabulary')
      expect(vi.mocked(listBusinessTermsForGlossary).mock.calls.map(([id]) => id)).toEqual([11, 13])
      const names = () =>
        wrapper.findAll('tbody .business-terms-card__term a').map((link) => link.text())
      expect(names()).toEqual([
        'Secret concept',
        ...Array.from({ length: 19 }, (_, index) => `Term ${String(index + 1).padStart(2, '0')}`),
      ])
      await wrapper.get('button[aria-label="Page 2"]').trigger('click')
      expect(names()).toEqual(
        Array.from({ length: 6 }, (_, index) => `Term ${String(index + 20).padStart(2, '0')}`),
      )
      wrapper.findComponent(MarketplaceSearchField).vm.$emit('update:modelValue', 'Term 25')
      await flushAsyncViews()
      expect(names()).toEqual(['Term 25'])
      expect(wrapper.find('button[aria-label="Page 2"]').exists()).toBe(false)
      await wrapper.get('.marketplace-filter-panel__heading button').trigger('click')
      expect(wrapper.findComponent(DomainFilterDropdown).exists()).toBe(false)
      expect(names()).toEqual(['Term 25'])
      await wrapper.setProps({ domainId: 2 })
      await flushAsyncViews()
      expect(names()).toEqual(['Balance'])
      expect(wrapper.findComponent(MarketplaceSearchField).props('modelValue')).toBe('')
      expect(wrapper.find('a[href="#business-terms/23"]').exists()).toBe(false)
    } finally {
      wrapper.unmount()
    }
  })

  it('keeps tag results and reset inside the embedded Domain', async () => {
    const wrapper = mount(BusinessTermsOverview, { props: { domainId: 1, embedded: true } })
    try {
      await flushAsyncViews()
      const tagsFilter = wrapper
        .findAllComponents(FilterDropdown)
        .find((filter) => filter.props('id') === 'business-terms-tag-filter')!
      vi.mocked(listBusinessTerms).mockResolvedValue(terms)
      tagsFilter.vm.$emit('update:modelValue', ['51'])
      await flushAsyncViews()
      expect(wrapper.get('tbody').text()).toContain('Customer')
      expect(wrapper.get('tbody').text()).not.toContain('Balance')
      await wrapper.get('.marketplace-filter-panel__heading button').trigger('click')
      await flushAsyncViews()
      expect(wrapper.get('tbody').text()).toContain('Secret concept')
      expect(wrapper.get('tbody').text()).not.toContain('Balance')
    } finally {
      wrapper.unmount()
    }
  })

  it('identifies CDE-linked terms and filters them from the terms sidebar, with reset support', async () => {
    const designation: CDE = {
      id: 1,
      business_term_id: 21,
      business_term: { id: 21, name: 'Customer' },
      data_domain_id: null,
      data_domain: null,
      scope: 'ENTERPRISE',
      is_enterprise: true,
      criticality: 'HIGH',
      status: 'RETIRED',
      justification: 'Customer identity is governed across domains.',
      business_impact: null,
      owner_id: null,
      steward_id: null,
      approved_by: null,
      approved_at: null,
      retired_by: null,
      retired_at: null,
      review_date: null,
      created_by: 1,
      row_version: 1,
      created_at: '',
      updated_at: '',
    }
    // The relationship can occur beyond the first designation page or in any lifecycle state.
    vi.mocked(listCDEs).mockImplementation(async (params) => ({
      items:
        params.get('offset') === '0'
          ? Array.from({ length: 100 }, () => ({ ...designation, business_term_id: 999 }))
          : [designation],
      total: 101,
      offset: Number(params.get('offset')),
      limit: 100,
    }))
    const wrapper = mount(BusinessTermsOverview)
    await flushAsyncViews()
    // Term discovery uses its own semantic artwork, distinct from its parent Glossary.
    expect(wrapper.get('.entity-hero--bleed').attributes('data-hero-family')).toBe('business-term')
    const criticalIcon = wrapper.get('a[href="#business-terms/21"] .entity-icon')
    expect(criticalIcon.attributes('data-entity-type')).toBe('critical_data_element')
    expect(criticalIcon.find('.lucide-shield-check.entity-icon__glyph').exists()).toBe(true)
    expect(criticalIcon.attributes('style')).toContain('var(--entity-critical-data-element-color)')
    const normalIcon = wrapper.get('a[href="#business-terms/22"] .entity-icon')
    expect(normalIcon.attributes('data-entity-type')).toBe('business_term')
    expect(normalIcon.find('.lucide-book-open.entity-icon__glyph').exists()).toBe(true)
    expect(normalIcon.attributes('style')).toContain('var(--entity-glossary-color)')

    await chooseSelectOption(wrapper, 'business-terms-cde-filter', 'Has CDE designation')
    expect(wrapper.get('tbody').text()).toContain('Customer')
    expect(wrapper.get('tbody').text()).not.toContain('Balance')

    // Designation filtering composes with the existing lifecycle filters.
    wrapper.findAllComponents(FilterDropdown)[0].vm.$emit('update:modelValue', ['draft'])
    await flushAsyncViews()
    expect(wrapper.text()).toContain('No business terms match your filters')
    await wrapper.get('.marketplace-filter-panel__heading button').trigger('click')
    await flushAsyncViews()
    expect(wrapper.get('#business-terms-cde-filter').text()).toContain('All designations')
    expect(wrapper.get('tbody').text()).toContain('Customer')
    expect(wrapper.get('tbody').text()).toContain('Balance')
    wrapper.unmount()
  })

  it('keeps public terms available and retries unavailable designation reads', async () => {
    vi.mocked(listCDEs).mockRejectedValueOnce(new Error('Unavailable'))
    const wrapper = mount(BusinessTermsOverview)
    await flushAsyncViews()
    expect(wrapper.text()).toContain('CDE designations are unavailable.')
    expect(wrapper.find('tbody').exists()).toBe(true)
    await wrapper
      .findAll('button')
      .find((button) => button.text() === 'Retry designations')!
      .trigger('click')
    await flushAsyncViews()
    expect(wrapper.find('a[href="#business-terms/21"] .lucide-book-open').exists()).toBe(true)
    wrapper.unmount()
  })

  it('shows terms only from public glossaries and exposes read-only discovery controls', async () => {
    const wrapper = mount(BusinessTermsOverview)
    expect(wrapper.get('[role="status"]').text()).toContain('Loading business terms')
    await flushAsyncViews()

    expect(wrapper.get('.marketplace-brand-statement').text()).toBe(
      'One language. Shared understanding.',
    )
    expect(wrapper.text()).not.toContain('Business vocabulary')
    expect(wrapper.text()).toContain('Customer')
    expect(wrapper.text()).toContain('Balance')
    expect(wrapper.text()).not.toContain('Secret concept')
    expect(wrapper.text()).not.toContain('Private vocabulary')
    expect(wrapper.text()).not.toContain('Import')
    expect(wrapper.text()).not.toContain('Relationships')
    expect(wrapper.text()).not.toContain('Graph')
    expect(wrapper.text()).not.toContain('About this glossary')
    wrapper.unmount()
  })

  it('shows a load failure and allows the public catalogue to be retried', async () => {
    vi.mocked(listGlossaries).mockRejectedValueOnce(new Error('Request failed'))
    const wrapper = mount(BusinessTermsOverview)
    await flushAsyncViews()

    expect(wrapper.text()).toContain('Business terms could not be loaded')

    await wrapper.get('button').trigger('click')
    await flushAsyncViews()

    expect(wrapper.text()).toContain('Customer')
    wrapper.unmount()
  })

  it('explains when public glossaries do not have any active terms yet', async () => {
    vi.mocked(listBusinessTerms).mockResolvedValueOnce([])
    const wrapper = mount(BusinessTermsOverview)
    await flushAsyncViews()

    expect(wrapper.text()).toContain('No business terms available')
    expect(wrapper.text()).not.toContain('No business terms match your filters')
    wrapper.unmount()
  })

  it('filters by Data Domain, glossary and search text', async () => {
    const wrapper = mount(BusinessTermsOverview)
    await flushAsyncViews()

    const domainFilter = wrapper.findComponent(DomainFilterDropdown)
    const glossaryFilter = wrapper.getComponent(AppSelect)
    domainFilter.vm.$emit('update:modelValue', ['1'])
    await flushAsyncViews()
    expect(wrapper.text()).toContain('Customer')
    expect(wrapper.text()).not.toContain('Balance')
    glossaryFilter.vm.$emit('update:modelValue', 11)
    await flushAsyncViews()
    const search = wrapper.findComponent(MarketplaceSearchField)
    search.vm.$emit('update:modelValue', 'not present')
    await flushAsyncViews()
    expect(wrapper.text()).toContain('No business terms match your filters')
    wrapper.unmount()
  })

  it.each([false, true])(
    'keeps eligible child scopes in the tree (Business Layer: %s)',
    async (businessLayer) => {
      // A structural ancestor explains a public glossary's location without exposing a new scope.
      vi.mocked(listDomains).mockResolvedValue([
        ...domains.map((domain) => ({ ...domain, parent_domain_id: domain.id === 1 ? 3 : null })),
        { ...domains[0], id: 3, name: 'International', parent_domain_id: null },
        { ...domains[0], id: 4, name: 'Unrelated', parent_domain_id: null },
      ])
      if (businessLayer)
        vi.mocked(listBusinessTerms).mockResolvedValue(
          terms.map((term) => ({ ...term, kind: 'business_object' as const })),
        )
      const wrapper = mount(BusinessTermsOverview, {
        props: { businessLayer },
        global: { stubs: { GlossaryOverview: true } },
      })
      try {
        await flushAsyncViews()
        if (businessLayer) await wrapper.get('#business-layer-items-tab').trigger('click')
        await chooseSelectOption(wrapper, 'business-terms-domain-filter', 'Customer')
        expect(wrapper.get('tbody').text()).toContain('Customer')
        expect(wrapper.get('tbody').text()).not.toContain('Balance')
        await wrapper.get('#business-terms-domain-filter-trigger').trigger('click')
        const menu = document.getElementById('business-terms-domain-filter-panel')!
        expect(menu.querySelector<HTMLInputElement>('[value="3"]')!.disabled).toBe(true)
        expect(menu.textContent).not.toContain('Customer')
        expect(menu.textContent).not.toContain('Unrelated')
        await wrapper.get('#business-terms-domain-filter-trigger').trigger('click')
        await chooseSelectOption(wrapper, 'business-terms-domain-filter', 'All domains')
        expect(wrapper.get('tbody').text()).toContain('Balance')
      } finally {
        wrapper.unmount()
      }
    },
  )

  it('filters by published or draft status and applies selected tags', async () => {
    const wrapper = mount(BusinessTermsOverview)
    await flushAsyncViews()

    const statusFilter = wrapper
      .findAllComponents(FilterDropdown)
      .find((filter) => filter.props('id') === 'business-terms-status-filter')!
    const tagsFilter = wrapper
      .findAllComponents(FilterDropdown)
      .find((filter) => filter.props('id') === 'business-terms-tag-filter')!
    expect(statusFilter.props('options')).toEqual([
      { value: 'published', label: 'Published' },
      { value: 'draft', label: 'Draft' },
    ])
    expect(tagsFilter.props('options')).toEqual([{ value: '51', label: 'Sensitive' }])

    statusFilter.vm.$emit('update:modelValue', ['draft'])
    await flushAsyncViews()
    expect(wrapper.text()).toContain('Balance')
    expect(wrapper.text()).not.toContain('Customer vocabulary')

    statusFilter.vm.$emit('update:modelValue', ['published'])
    await flushAsyncViews()
    expect(wrapper.text()).toContain('Customer vocabulary')
    expect(wrapper.text()).not.toContain('Balance')

    tagsFilter.vm.$emit('update:modelValue', ['51'])
    await flushAsyncViews()
    expect(listBusinessTerms).toHaveBeenLastCalledWith(
      { tagIds: [51], kinds: ['business_term'] },
      expect.any(AbortSignal),
    )
    expect(wrapper.text()).toContain('Customer vocabulary')
    expect(wrapper.text()).not.toContain('Balance')

    wrapper.unmount()
  })

  it('opens a selected term detail without providing glossary editing actions', async () => {
    const wrapper = mount(BusinessTermsOverview)
    await flushAsyncViews()

    await wrapper.get('a[href="#business-terms/21"]').trigger('click')

    expect(wrapper.emitted('navigate')).toEqual([['business-terms/21']])
    wrapper.unmount()
  })
})

// The Business layer shares the term table while keeping its catalogue scope explicit.
describe('Business layer overview', () => {
  it('shows only Objects and Attributes and filters by kind', async () => {
    vi.mocked(listDomains).mockResolvedValue(domains)
    vi.mocked(listGlossaries).mockResolvedValue(glossaries)
    vi.mocked(listCDEs).mockResolvedValue({ items: [], total: 0, offset: 0, limit: 100 })
    vi.mocked(listTags).mockResolvedValue({ items: [], total: 0 })
    vi.mocked(listBusinessTerms).mockResolvedValue([
      { ...terms[0], kind: 'business_object' },
      { ...terms[1], kind: 'business_attribute' },
      { ...terms[0], id: 99, name: 'General term', kind: 'business_term' },
    ])
    // Mount in the document so the inactive tab panel's styles are resolved.
    const wrapper = mount(BusinessTermsOverview, {
      attachTo: document.body,
      props: {
        businessLayer: true,
        currentUser: {
          id: 1,
          username: 'alice',
          firstname: 'Alice',
          lastname: 'Example',
          email: 'alice@example.test',
          is_disabled: false,
          roles_and_responsibilities: [],
          role: 'admin',
        },
      },
      global: { stubs: { GlossaryOverview: true } },
    })
    await flushAsyncViews()
    expect(wrapper.get('h1').text()).toBe('Business layer')
    expect(wrapper.get('.entity-hero--bleed').attributes('style')).toContain(
      'hero-business-layer-calm.svg',
    )
    // The Business layer shares the branded hero treatment used by other catalogue pages.
    expect(wrapper.get('.domains-hero__actions .marketplace-brand-statement').text()).toBe(
      'Shared concepts. Connected business.',
    )
    // Collections lead the catalogue; item browsing remains the adjacent secondary view.
    expect(wrapper.findAll('[role="tab"]').map((tab) => tab.text())).toEqual([
      'Collections',
      'Objects & attributes',
    ])
    expect(wrapper.get('#business-layer-collections-tab').attributes('aria-selected')).toBe('true')
    expect(wrapper.get('#business-layer-collections-tab').attributes('tabindex')).toBe('0')
    expect(wrapper.find('glossary-overview-stub').exists()).toBe(true)
    expect(wrapper.get('#business-layer-items').isVisible()).toBe(false)
    expect(wrapper.find('.marketplace-page-header__action-group').exists()).toBe(false)
    await wrapper.get('#business-layer-items-tab').trigger('click')
    expect(wrapper.get('#business-layer-items-tab').attributes('aria-selected')).toBe('true')
    expect(wrapper.text()).toContain('Customer')
    expect(wrapper.text()).toContain('Balance')
    expect(wrapper.text()).not.toContain('General term')
    expect(listGlossaries).toHaveBeenCalledWith('collections')
    expect(listBusinessTerms).toHaveBeenCalledWith(
      {
        kinds: ['business_object', 'business_attribute'],
      },
      expect.any(AbortSignal),
    )
    const filter = wrapper.findAllComponents(AppSelect)[0]
    filter.vm.$emit('update:modelValue', 'business_attribute')
    await flushAsyncViews()
    expect(wrapper.find('tbody').text()).toContain('Balance')
    expect(wrapper.find('tbody').text()).not.toContain('Customer')
    wrapper.unmount()
  })
})

it('cancels all outstanding catalogue and enrichment reads on unmount', async () => {
  // Leaving the screen must prevent both term-page drains and optional relationship work from continuing.
  const wrapper = mount(BusinessTermsOverview)
  await flushAsyncViews()
  const signal = vi.mocked(listBusinessTerms).mock.calls.slice(-1)[0][1]
  expect(signal?.aborted).toBe(false)
  wrapper.unmount()
  expect(signal?.aborted).toBe(true)
})

it('keeps the primary terms readable when optional Tag choices fail', async () => {
  // Tag discovery has its own recovery path and cannot replace the public catalogue with an error.
  vi.mocked(listTags).mockRejectedValueOnce(new Error('Unavailable'))
  const wrapper = mount(BusinessTermsOverview)
  await flushAsyncViews()
  expect(wrapper.find('tbody').exists()).toBe(true)
  expect(wrapper.text()).toContain('Tag choices are unavailable')
  expect(
    wrapper
      .findAllComponents(FilterDropdown)
      .find((filter) => filter.props('id') === 'business-terms-tag-filter')!
      .props('disabled'),
  ).toBe(true)
  wrapper.unmount()
})

it.each([false, true])(
  'keeps an unavailable designation filter distinct from no matches (Business Layer: %s)',
  async (businessLayer) => {
    // A retained designation selection must never turn an unknown lookup into an empty classified population.
    vi.mocked(listCDEs).mockRejectedValueOnce(new Error('Unavailable'))
    vi.mocked(listBusinessTerms).mockResolvedValue(
      terms.map((term) => ({
        ...term,
        kind: businessLayer ? ('business_object' as const) : ('business_term' as const),
      })),
    )
    const wrapper = mount(BusinessTermsOverview, {
      props: { businessLayer },
      global: { stubs: { GlossaryOverview: true } },
    })
    await flushAsyncViews()
    if (businessLayer) await wrapper.get('#business-layer-items-tab').trigger('click')
    const filterId = businessLayer ? 'business-layer-cde-filter' : 'business-terms-cde-filter'
    const picker = wrapper
      .findAllComponents(AppSelect)
      .find((select) => select.find(`#${filterId}`).exists())!
    expect(wrapper.get(`#${filterId}`).attributes('disabled')).toBeDefined()
    picker.vm.$emit('update:modelValue', 'yes')
    await flushAsyncViews()
    expect(wrapper.text()).toContain('designation filter is unavailable')
    await wrapper
      .findAll('button')
      .find((button) => button.text() === 'Retry designations')!
      .trigger('click')
    await flushAsyncViews()
    expect(wrapper.get(`#${filterId}`).attributes('disabled')).toBeUndefined()
    expect(wrapper.text()).not.toContain('designation filter is unavailable')
    wrapper.unmount()
  },
)
