import { flushPromises, mount } from '@vue/test-utils'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import SearchResultsPage from './SearchResultsPage.vue'
import { chooseSelectOption } from '../../testUtils'
import type { SearchResponse, SearchResultItem } from '../../services/search'
import type { User } from '../../services/auth'
import { listDomains } from '../../services/domains'

vi.mock('../../services/domains', async (original) => ({
  ...(await original<typeof import('../../services/domains')>()),
  listDomains: vi.fn(),
}))
const hierarchy = [
  { id: 10, name: 'International', description: '', functional_owner_id: 1, icon: null },
  {
    id: 12,
    name: 'Belgium',
    description: '',
    functional_owner_id: 1,
    icon: null,
    parent_domain_id: 10,
  },
  {
    id: 13,
    name: 'Czechia',
    description: '',
    functional_owner_id: 1,
    icon: null,
    parent_domain_id: 10,
  },
  { id: 14, name: 'Unrelated', description: '', functional_owner_id: 1, icon: null },
]

const currentUser: User = {
  id: 1,
  username: 'marketplace-admin',
  firstname: 'Market',
  lastname: 'Admin',
  email: 'admin@example.test',
  is_disabled: false,
  roles_and_responsibilities: [],
  role: 'admin',
}

const asset = {
  entity_type: 'data_asset' as const,
  id: 5,
  title: 'dim_customer',
  subtitle: 'EDW.DWH.DIM_CUSTOMER',
  description: 'Customer master data.',
  is_disabled: false,
  roles_and_responsibilities: [],
  domain_name: null,
  source_system_id: 3,
  source_system_name: 'Warehouse',
  status: 'active',
  owner_id: null,
  owner_name: null,
  entity_subtype: 'table',
  updated_at: '2026-10-12T12:00:00',
}
const product = {
  entity_type: 'data_product' as const,
  id: 7,
  title: 'Customer 360',
  subtitle: null,
  description: 'Trusted customer data.',
  domain_id: 12,
  domain_name: 'Customer',
  source_system_id: null,
  source_system_name: null,
  status: 'published',
  owner_id: 1,
  owner_name: 'Market Admin',
  entity_subtype: null,
  updated_at: '2026-10-12T12:00:00',
}

function searchResponse(results: SearchResultItem[] = [asset, product]): SearchResponse {
  return {
    query: 'customer',
    total: 2,
    counts: {
      data_assets: 1,
      data_products: 1,
      critical_data_elements: 0,
      business_terms: 0,
      domains: 0,
      use_cases: 0,
      glossaries: 0,
      users: 0,
    },
    results,
    facets: {
      domains: [{ id: 12, label: 'Customer', count: 1 }],
      source_systems: [{ id: 3, label: 'Warehouse', count: 1 }],
      owners: [{ id: 1, label: 'Market Admin', count: 1 }],
      statuses: [{ value: 'published', count: 1 }],
    },
  }
}

function response(body: unknown) {
  return new Response(JSON.stringify(body), { status: 200 })
}

beforeEach(() => {
  vi.mocked(listDomains).mockReset().mockResolvedValue([])
  window.history.replaceState(null, '', '/#search?q=customer')
  vi.stubGlobal(
    'fetch',
    vi.fn().mockImplementation((input: string) => {
      const url = new URL(input, window.location.origin)
      return Promise.resolve(
        response(
          url.searchParams.get('entity_type') === 'data_product'
            ? searchResponse([product])
            : searchResponse(),
        ),
      )
    }),
  )
})

afterEach(() => {
  vi.unstubAllGlobals()
  window.history.replaceState(null, '', '/')
})

describe('SearchResultsPage', () => {
  it('uses the Collection destination in grouped and scoped Glossary search results', async () => {
    const body = searchResponse([
      { ...product, entity_type: 'glossary', entity_subtype: 'collection', title: 'AMLR' },
    ])
    body.counts = { ...body.counts, data_assets: 0, data_products: 0, glossaries: 1 }
    body.total = 1
    vi.mocked(fetch).mockImplementation(async () => response(body))
    for (const suffix of ['', '&type=glossaries']) {
      window.history.replaceState(null, '', `/#search?q=AMLR${suffix}`)
      const wrapper = mount(SearchResultsPage, {
        props: { currentUser },
        global: { stubs: { Teleport: true } },
      })
      try {
        await flushPromises()
        expect(wrapper.get('a[href="#business-layer/collections/7"]').text()).toContain('AMLR')
      } finally {
        wrapper.unmount()
      }
    }
  })

  it('reuses the compact Domain tree with exact search counts and independent checkbox scope', async () => {
    vi.mocked(listDomains).mockResolvedValue(hierarchy)
    const body = searchResponse()
    body.facets.domains = [
      { id: 10, label: 'International', count: 9 },
      { id: 12, label: 'Belgium', count: 3 },
      { id: 13, label: 'Czechia', count: 2 },
    ]
    vi.mocked(globalThis.fetch).mockImplementation(async () => response(body))
    const wrapper = mount(SearchResultsPage, {
      props: { currentUser },
      global: { stubs: { Teleport: true } },
    })
    await flushPromises()
    await wrapper.get('#search-domain-trigger').trigger('click')
    await flushPromises()
    const tree = wrapper.get('[aria-label="Data Domain filters"]')
    expect(tree.get('.filter-tree__count').text()).toBe('9')
    expect(tree.text()).not.toContain('Unrelated')
    expect(tree.find('input[value="12"]').exists()).toBe(false)
    const reads = vi.mocked(globalThis.fetch).mock.calls.length
    await tree.get('[aria-label="Expand International"]').trigger('click')
    expect(vi.mocked(globalThis.fetch)).toHaveBeenCalledTimes(reads)
    expect(tree.findAll('.filter-tree__count').map((count) => count.text())).toEqual([
      '9',
      '3',
      '2',
    ])
    await tree.get('#search-domain-search').setValue('Belgium')
    expect(tree.findAll('.filter-tree__row label').map((label) => label.text())).toEqual([
      'International',
      'Belgium',
    ])
    expect(vi.mocked(globalThis.fetch)).toHaveBeenCalledTimes(reads)
    await tree.get('input[value="10"]').setValue(true)
    await flushPromises()
    expect(new URLSearchParams(window.location.hash.split('?')[1]).getAll('domain_ids')).toEqual([
      '10',
    ])
    expect(tree.get<HTMLInputElement>('input[value="12"]').element.checked).toBe(false)
    await tree.get('input[value="10"]').setValue(false)
    await tree.get('input[value="12"]').setValue(true)
    await tree.get('#search-domain-search').setValue('Czechia')
    await tree.get('input[value="13"]').setValue(true)
    await flushPromises()
    expect(new URLSearchParams(window.location.hash.split('?')[1]).getAll('domain_ids')).toEqual([
      '12',
      '13',
    ])
    expect(tree.get<HTMLInputElement>('input[value="10"]').element.checked).toBe(false)
    expect(tree.get('.filter-tree__count').text()).toBe('9')
    wrapper.unmount()
  })

  it('refreshes parent and child counts from the main query, not from local Domain-name search', async () => {
    vi.mocked(listDomains).mockResolvedValue(hierarchy)
    vi.mocked(globalThis.fetch).mockImplementation(async (input) => {
      const body = searchResponse()
      const payments =
        new URL(String(input), window.location.origin).searchParams.get('q') === 'payments'
      body.facets.domains = [
        { id: 10, label: 'International', count: payments ? 4 : 9 },
        { id: 12, label: 'Belgium', count: payments ? 1 : 3 },
      ]
      return response(body)
    })
    const wrapper = mount(SearchResultsPage, {
      props: { currentUser },
      global: { stubs: { Teleport: true } },
    })
    await flushPromises()
    await wrapper.get('#search-domain-trigger').trigger('click')
    await flushPromises()
    await wrapper.get('#search-domain-search').setValue('Belgium')
    expect(wrapper.findAll('.filter-tree__count').map((count) => count.text())).toEqual(['9', '3'])
    window.history.replaceState({ marketplacePosition: 8, origin: 'catalogue' }, '', location.href)
    await wrapper.get('[aria-label="Search the Marketplace"]').setValue('payments')
    await wrapper.get('form[role="search"]').trigger('submit')
    expect(window.history.state).toMatchObject({ marketplacePosition: 9, origin: 'catalogue' })
    await flushPromises()
    expect(wrapper.findAll('.filter-tree__count').map((count) => count.text())).toEqual(['4', '1'])
    expect(listDomains).toHaveBeenCalledTimes(1)
    wrapper.unmount()
  })

  it('adds disabled ancestor paths without inventing counts for facets omitted by search', async () => {
    vi.mocked(listDomains).mockResolvedValue(hierarchy)
    const wrapper = mount(SearchResultsPage, {
      props: { currentUser },
      global: { stubs: { Teleport: true } },
    })
    await flushPromises()
    await wrapper.get('#search-domain-trigger').trigger('click')
    await flushPromises()
    const parent = wrapper.get('input[value="10"]')
    expect(parent.attributes('disabled')).toBeDefined()
    expect(parent.element.closest('li')!.querySelector('.filter-tree__count')).toBeNull()
    await wrapper.get('#search-domain-search').setValue('Customer')
    const labels = wrapper.findAll('.filter-tree__row label').map((label) => label.text())
    expect(labels).toEqual(['International', 'Customer'])
    expect(wrapper.get('.filter-tree__count').text()).toBe('1')
    expect(wrapper.text()).not.toContain('Unrelated')
    wrapper.unmount()
  })

  it('keeps results visible and retries a failed hierarchy read without changing search scope', async () => {
    vi.mocked(listDomains)
      .mockRejectedValueOnce(new Error('Domain hierarchy unavailable'))
      .mockResolvedValue(hierarchy)
    const wrapper = mount(SearchResultsPage, {
      props: { currentUser },
      global: { stubs: { Teleport: true } },
    })
    await flushPromises()
    const section = wrapper.get('[aria-label="Data Domain filters"]')
    expect(section.get('[role="alert"]').text()).toBe('Domain hierarchy unavailable')
    expect(section.find('.filter-tree').exists()).toBe(false)
    expect(wrapper.text()).toContain('Customer 360')
    await section.get('.retry-notice button').trigger('click')
    await flushPromises()
    expect(section.find('[role="alert"]').exists()).toBe(false)
    await wrapper.get('#search-domain-trigger').trigger('click')
    await flushPromises()
    expect(section.find('.filter-tree').exists()).toBe(true)
    expect(window.location.hash).toBe('#search?q=customer')
    wrapper.unmount()
  })

  it('keeps the initial search page free of duplicate category navigation', async () => {
    // Before a search, the sidebar still offers the catalogue's content types.
    window.history.replaceState(null, '', '/#search')
    const wrapper = mount(SearchResultsPage, {
      props: { currentUser },
      global: { stubs: { Teleport: true } },
    })
    await flushPromises()
    expect(wrapper.find('.search-content-tabs').exists()).toBe(false)
    expect(wrapper.get('.search-content-types').text()).toContain('Data products')
    expect(wrapper.text()).toContain('Search the Marketplace')
    wrapper.unmount()
  })

  it('keeps content-type filtering in the sidebar without a duplicate result tab bar', async () => {
    // Included result families remain bookmarkable through the existing sidebar controls.
    const wrapper = mount(SearchResultsPage, {
      props: { currentUser },
      global: { stubs: { Teleport: true } },
    })
    await flushPromises()
    expect(wrapper.find('.search-content-tabs').exists()).toBe(false)
    await wrapper.get('.search-content-types input[value="data_product"]').setValue(true)
    await flushPromises()
    expect(window.location.hash).toContain('content_types=data_product')
    expect(
      vi
        .mocked(globalThis.fetch)
        .mock.calls.some(([input]) =>
          new URL(String(input), window.location.origin).searchParams
            .getAll('content_types')
            .includes('data_product'),
        ),
    ).toBe(true)
    wrapper.unmount()
  })

  it('lets an unassigned guest discover people and open their profiles', async () => {
    // Read-only profile discovery must not send guests to administrator-only account management.
    const person = {
      ...product,
      entity_type: 'user' as const,
      id: 23,
      title: 'Customer Steward',
      subtitle: 'customer-steward',
    }
    vi.stubGlobal(
      'fetch',
      vi.fn().mockResolvedValue(
        response({
          ...searchResponse(),
          total: 1,
          counts: { ...searchResponse().counts, data_assets: 0, data_products: 0, users: 1 },
          results: [person],
        }),
      ),
    )
    const wrapper = mount(SearchResultsPage, {
      props: { currentUser: { ...currentUser, role: 'guest' } },
    })
    await flushPromises()
    expect(wrapper.get('.search-content-types').text()).toContain('Users')
    const profile = wrapper.get('a[href="#users/23"]')
    await profile.trigger('click')
    expect(wrapper.emitted('navigate')?.slice(-1)[0]).toEqual(['users/23'])
    wrapper.unmount()
  })

  it.each([
    ['data-products', 'data_product', 'Data products'],
    ['domains', 'domain', 'Domains'],
    ['business-terms', 'business_term', 'Business terms'],
    ['critical-data-elements', 'critical_data_element', 'Critical data elements'],
    ['use-cases', 'use_case', 'Use cases'],
    ['users', 'user', 'Users'],
    ['data-assets', 'data_asset', 'Data assets'],
    ['glossaries', 'glossary', 'Glossaries'],
    ['logical-data-models', 'logical_data_model', 'Logical Data Models'],
    ['logical-entities', 'logical_entity', 'Logical Entities'],
    ['logical-attributes', 'logical_attribute', 'Logical Attributes'],
    ['business-rules', 'business_rule', 'Business Rules'],
  ])('restores the %s scope from a discovery submission', async (slug, entityType, label) => {
    // A shared search URL must restore both the visible category and the server-side filter.
    window.history.replaceState(null, '', `/#search?q=customer&type=${slug}`)
    const wrapper = mount(SearchResultsPage, {
      props: { currentUser },
      global: { stubs: { Teleport: true } },
    })
    try {
      await flushPromises()
      expect(wrapper.get('#navigation-search-scope').text()).toContain(label)
      expect(
        vi.mocked(globalThis.fetch).mock.calls.some(([input]) => {
          const params = new URL(String(input), window.location.origin).searchParams
          return params.get('q') === 'customer' && params.get('entity_type') === entityType
        }),
      ).toBe(true)
    } finally {
      wrapper.unmount()
    }
  })

  it('shows typed previews and opens a server-scoped content tab', async () => {
    const wrapper = mount(SearchResultsPage, {
      props: { currentUser },
      global: { stubs: { Teleport: true } },
    })
    await flushPromises()

    expect(wrapper.get('.search-results-hero p').text()).toContain('customer')
    expect(wrapper.get('.search-content-types').text()).toContain('Data assets(1)')
    expect(wrapper.findAll('.universal-result-title').map((link) => link.text())).toEqual([
      'dim_customer',
      'Customer 360',
    ])

    await chooseSelectOption(wrapper, 'navigation-search-scope', 'Data products')
    await flushPromises()

    expect(window.location.hash).toContain('type=data-products')
    expect(wrapper.findAll('.universal-result-title').map((link) => link.text())).toEqual([
      'Customer 360',
    ])
    expect(
      vi
        .mocked(globalThis.fetch)
        .mock.calls.some(
          ([input]) =>
            new URL(String(input), window.location.origin).searchParams.get('entity_type') ===
            'data_product',
        ),
    ).toBe(true)
  })

  it('clears sidebar filters while preserving the query', async () => {
    const wrapper = mount(SearchResultsPage, {
      props: { currentUser },
      global: { stubs: { Teleport: true } },
    })
    await flushPromises()
    await wrapper.get('#search-domain-trigger').trigger('click')
    await flushPromises()

    await wrapper.get('input[type="checkbox"][value="12"]').setValue(true)
    await flushPromises()
    expect(window.location.hash).toContain('domain_ids=12')

    await wrapper.get('.marketplace-filter-panel__heading button').trigger('click')
    await flushPromises()
    expect(window.location.hash).toContain('q=customer')
    expect(window.location.hash).not.toContain('domain_ids')
    expect(wrapper.get('.search-results-hero p').text()).toContain('customer')
  })

  it('shows a search-first state without issuing an empty query', async () => {
    window.history.replaceState(null, '', '/#search')
    const wrapper = mount(SearchResultsPage, {
      props: { currentUser },
      global: { stubs: { Teleport: true } },
    })
    await flushPromises()

    expect(wrapper.get('.search-empty-state h2').text()).toBe('Search the Marketplace')
    expect(globalThis.fetch).not.toHaveBeenCalled()
  })
})

describe('Critical Data Element discovery', () => {
  it('renders CDE previews and status, navigates to their stable designation ID, and scopes tabs', async () => {
    // A Term and its designation may share a title while linking to different detail experiences.
    const cde = {
      ...product,
      entity_type: 'critical_data_element' as const,
      id: 42,
      title: 'Customer Identifier',
      subtitle: 'Enterprise CDE',
      domain_id: null,
      domain_name: 'All domains',
      status: 'APPROVED',
      description: 'Critical reporting justification.',
    }
    const payload: SearchResponse = {
      ...searchResponse(),
      counts: { ...searchResponse().counts, critical_data_elements: 1 },
      total: 3,
      results: [asset, product, cde],
    }
    vi.stubGlobal(
      'fetch',
      vi.fn().mockImplementation(async () => response(payload)),
    )
    const wrapper = mount(SearchResultsPage, {
      props: { currentUser },
      global: { stubs: { Teleport: true } },
    })
    try {
      await flushPromises()
      expect(wrapper.get('.search-content-types').text()).toContain('Critical data elements(1)')
      expect(wrapper.text()).toContain('Enterprise CDE')
      expect(wrapper.text()).toContain('All domains')
      const designation = wrapper.get('a[href="#critical-data-elements/42"]')
      await designation.trigger('click')
      expect(wrapper.emitted('navigate')?.slice(-1)[0]).toEqual(['critical-data-elements/42'])
      await chooseSelectOption(wrapper, 'navigation-search-scope', 'Critical data elements')
      await flushPromises()
      expect(window.location.hash).toContain('type=critical-data-elements')
      expect(
        vi
          .mocked(globalThis.fetch)
          .mock.calls.some(([url]) => String(url).includes('entity_type=critical_data_element')),
      ).toBe(true)
      expect(wrapper.text()).toContain('Approved')
    } finally {
      wrapper.unmount()
    }
  })
})

// New catalogue families share the established grouped results and exact destination behavior.
it('shows logical parent context and latest Rule version and opens the matching concepts', async () => {
  const items: SearchResultItem[] = [
    {
      entity_type: 'logical_data_model',
      id: 3,
      logical_model_id: 3,
      title: 'Party model',
      subtitle: 'PARTY',
      status: 'published',
    },
    {
      entity_type: 'logical_entity',
      id: 11,
      logical_model_id: 3,
      title: 'Customer',
      subtitle: 'CUSTOMER · Party model',
      status: 'published',
    },
    {
      entity_type: 'logical_attribute',
      id: 31,
      logical_model_id: 3,
      title: 'Customer identifier',
      subtitle: 'CUSTOMER_ID · Customer → Party model',
      status: 'published',
    },
    {
      entity_type: 'business_rule',
      id: 8,
      title: 'Customer eligibility',
      subtitle: 'BR-CUSTOMER · Version 2',
      domain_name: 'Customer domain',
      status: 'draft',
    },
  ]
  const body = {
    ...searchResponse(items),
    total: 4,
    counts: {
      ...searchResponse().counts,
      data_assets: 0,
      data_products: 0,
      logical_data_models: 1,
      logical_entities: 1,
      logical_attributes: 1,
      business_rules: 1,
    },
  }
  vi.stubGlobal('fetch', vi.fn().mockResolvedValue(response(body)))
  const wrapper = mount(SearchResultsPage, {
    props: { currentUser },
    global: { stubs: { Teleport: true } },
  })
  await flushPromises()
  expect(wrapper.text()).toContain('CUSTOMER_ID · Customer → Party model')
  expect(wrapper.text()).toContain('BR-CUSTOMER · Version 2')
  expect(wrapper.text()).toContain('Customer domain')
  for (const [title, route] of [
    ['Party model', 'logical-data-models/3/entities'],
    ['Customer', 'logical-data-models/3/entities/11'],
    ['Customer identifier', 'logical-data-models/3/attributes/31'],
    ['Customer eligibility', 'business-rules/8'],
  ]) {
    const link = wrapper.findAll('a.universal-result-title').find((node) => node.text() === title)!
    expect(link.attributes('href')).toBe(`#${route}`)
    await link.trigger('click')
    expect(wrapper.emitted('navigate')?.slice(-1)[0]).toEqual([route])
  }
  wrapper.unmount()
})

it('keeps Data Domain and Application Domain filters distinct and clears unsupported application scope', async () => {
  // Each picker owns its own URL key even when the two domain records share an ID.
  const body: SearchResponse = {
    ...searchResponse(),
    facets: {
      ...searchResponse().facets,
      domains: [{ id: 7, label: 'Governance', count: 1 }],
      application_domains: [{ id: 7, label: 'Application', count: 1 }],
    },
  }
  vi.stubGlobal(
    'fetch',
    vi.fn().mockImplementation(() => Promise.resolve(response(body))),
  )
  const wrapper = mount(SearchResultsPage, {
    props: { currentUser },
    global: { stubs: { Teleport: true } },
  })
  await flushPromises()
  await wrapper.get('#search-domain-trigger').trigger('click')
  await flushPromises()
  await wrapper.get('[aria-label="Data Domain filters"] input[type="checkbox"]').setValue(true)
  await flushPromises()
  expect(window.location.hash).toContain('domain_ids=7')
  expect(window.location.hash).not.toContain('application_domain_ids')
  await wrapper
    .get('[aria-label="Application Domain filters"] input[type="checkbox"]')
    .setValue(true)
  await flushPromises()
  const params = new URLSearchParams(window.location.hash.split('?')[1])
  expect(params.getAll('domain_ids')).toEqual(['7'])
  expect(params.getAll('application_domain_ids')).toEqual(['7'])
  await chooseSelectOption(wrapper, 'navigation-search-scope', 'Business Rules')
  await flushPromises()
  expect(window.location.hash).toContain('domain_ids=7')
  expect(window.location.hash).not.toContain('application_domain_ids')
  wrapper.unmount()
})

it('preserves the existing Source System reset when returning from Assets to grouped results', async () => {
  // Returning to All must restore broad discovery instead of retaining the Asset-only source constraint.
  window.history.replaceState(null, '', '/#search?q=customer&type=data-assets&source_system_ids=3')
  const wrapper = mount(SearchResultsPage, {
    props: { currentUser },
    global: { stubs: { Teleport: true } },
  })
  await flushPromises()
  await chooseSelectOption(wrapper, 'navigation-search-scope', 'All')
  await flushPromises()
  expect(window.location.hash).toContain('q=customer')
  expect(window.location.hash).not.toContain('source_system_ids')
  wrapper.unmount()
})
