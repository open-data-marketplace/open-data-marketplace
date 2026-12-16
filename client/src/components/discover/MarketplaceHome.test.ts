import { flushPromises, mount } from '@vue/test-utils'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import MarketplaceHome from './MarketplaceHome.vue'
import { applyBranding, branding, heroStyle } from '../../services/branding'
import { chooseSelectOption } from '../../testUtils'

const domains = [
  {
    id: 7,
    name: 'Reporting',
    description: 'Backend reporting data.',
    functional_owner_id: 1,
    icon: 'chart-no-axes-combined',
  },
  {
    id: 9,
    name: 'Operations',
    description: 'Backend operational data.',
    functional_owner_id: 1,
    icon: null,
  },
]
const products = [7, 7, 100].map((domainId, index) => ({
  id: index + 1,
  domain_id: domainId,
  name: `Backend product ${index + 1}`,
  definition: 'Backend product definition.',
  icon: 'database',
  certification_status: index === 0,
  last_updated: '2026-10-01T12:00:00Z',
  type: 'subject-oriented',
  update_frequency: 'daily',
  data_product_owner_id: 1,
}))
const activities = Array.from({ length: 5 }, (_, index) => ({
  id: index + 1,
  user_id: 1,
  entity_type: 'data_product',
  entity_id: index + 1,
  event_type: 'view',
  timestamp: new Date().toISOString(),
  entity_name: `Recently visited product ${index + 1}`,
  glossary_id: null,
}))
const suggestionResponse = {
  query: 'Finance',
  total: 1,
  counts: {
    data_assets: 0,
    data_products: 1,
    critical_data_elements: 0,
    business_terms: 0,
    domains: 0,
    use_cases: 0,
    glossaries: 0,
    users: 0,
  },
  results: [
    {
      entity_type: 'data_product',
      id: 8,
      title: 'Finance Reporting',
      subtitle: null,
      description: 'Management and regulatory reporting.',
      domain_id: 9,
      domain_name: 'Finance',
      source_system_id: null,
      source_system_name: null,
      status: 'published',
      owner_id: 1,
      owner_name: 'Data owner',
      entity_subtype: null,
      updated_at: null,
    },
  ],
  facets: { domains: [], source_systems: [], owners: [], statuses: [] },
}

function response(body: unknown, status = 200) {
  return new Response(JSON.stringify(body), { status })
}

beforeEach(() => {
  vi.stubGlobal(
    'fetch',
    vi
      .fn()
      .mockImplementation((url: string) =>
        Promise.resolve(
          response(
            url.startsWith('/api/marketplace-activities')
              ? activities
              : url.startsWith('/api/domains')
                ? domains
                : products,
          ),
        ),
      ),
  )
})
afterEach(() => vi.unstubAllGlobals())

describe('MarketplaceHome', () => {
  it('frames the building inside a decorative leaf with a translucent brand glaze', () => {
    // Visitors see the building rather than the empty sky, with the tint confined to the photo leaf.
    const wrapper = mount(MarketplaceHome, { props: { route: 'discover' } })
    try {
      const leaf = wrapper.get('.marketplace-feature__leaf')
      expect(leaf.attributes('aria-hidden')).toBe('true')
      expect(leaf.get('image').attributes('href')).toContain('marketplace-leaf-city.webp')
      expect(leaf.get('image').attributes('preserveAspectRatio')).toBe('xMidYMid slice')
      const glaze = leaf.get('g[clip-path] .marketplace-feature__photo-glaze')
      expect(glaze.attributes('fill')).toBe('var(--landing-leaf-photo-tint)')
      expect(glaze.attributes('opacity')).toBe('var(--landing-leaf-photo-tint-opacity)')
    } finally {
      wrapper.unmount()
    }
  })

  it.each([
    { hero: null, focal_x: 100, focal_y: 50, bundledCrop: true },
    { hero: null, focal_x: 25, focal_y: 50, bundledCrop: false },
    { hero: null, focal_x: 100, focal_y: 75, bundledCrop: false },
    { hero: 'uploaded-hero', focal_x: 100, focal_y: 50, bundledCrop: false },
  ])('respects the configured hero crop: %j', async ({ bundledCrop, ...profile }) => {
    // Default artwork uses its responsive composition; administrator choices keep their saved crop.
    const original = { ...branding.value }
    applyBranding({ ...original, ...profile })
    const wrapper = mount(MarketplaceHome, { props: { route: 'discover' } })
    try {
      await flushPromises()
      const style = wrapper.get<HTMLElement>('.hero').element.style
      expect(style.backgroundPosition).toBe(
        bundledCrop
          ? 'var(--nn-bundled-hero-position)'
          : heroStyle(branding.value).backgroundPosition,
      )
      expect(style.backgroundSize).toBe(bundledCrop ? 'var(--nn-bundled-hero-size)' : '')
    } finally {
      wrapper.unmount()
      applyBranding(original)
    }
  })

  it.each(['click', 'keyboard'] as const)(
    'opens an AMLR Collection suggestion by %s with its Collection identity',
    async (interaction) => {
      vi.mocked(fetch).mockImplementation(async (input) =>
        response(
          String(input).startsWith('/api/search')
            ? [
                {
                  ...suggestionResponse.results[0],
                  entity_type: 'glossary',
                  entity_subtype: 'collection',
                  id: 69,
                  title: 'AMLR',
                },
              ]
            : [],
        ),
      )
      const wrapper = mount(MarketplaceHome, { props: { route: 'discover' } })
      try {
        await wrapper.get('input[type="search"]').setValue('AMLR')
        await vi.waitFor(() => expect(wrapper.find('.search-suggestion').exists()).toBe(true))
        expect(wrapper.get('.marketplace-typeahead__badge').text()).toBe('Collection')
        if (interaction === 'keyboard') {
          await wrapper.get('input[type="search"]').trigger('keydown', { key: 'ArrowDown' })
          await wrapper.get('input[type="search"]').trigger('keydown', { key: 'Enter' })
        } else await wrapper.get('.search-suggestion').trigger('click')
        expect(wrapper.emitted('navigate')?.[0]).toEqual(['business-layer/collections/69'])
      } finally {
        wrapper.unmount()
      }
    },
  )

  it.each([
    ['All', null],
    ['Data products', 'data-products'],
    ['Domains', 'domains'],
    ['Business terms', 'business-terms'],
    ['Use cases', 'use-cases'],
    ['Owners', 'users'],
    ['Critical data elements', 'critical-data-elements'],
  ] as const)(
    'preserves the %s dropdown scope when submitting full search',
    async (label, type) => {
      // Encoded queries and selected categories must survive navigation to the results page.
      const wrapper = mount(MarketplaceHome, { props: { route: 'discover' } })
      try {
        await chooseSelectOption(wrapper, 'search-scope', label)
        await wrapper.get('input[type="search"]').setValue('  Risk & Finance? #1  ')
        await wrapper.get('.search-form').trigger('submit')
        const route = String(wrapper.emitted('navigate')?.[0]?.[0])
        const params = new URLSearchParams(route.split('?')[1])
        expect(route.startsWith('search?')).toBe(true)
        expect(params.get('q')).toBe('Risk & Finance? #1')
        expect(params.get('type')).toBe(type)
      } finally {
        wrapper.unmount()
      }
    },
  )

  it('submits all content after toggling the selected category chip off', async () => {
    // Chip selection must apply the same scope as the dropdown and support clearing it.
    const wrapper = mount(MarketplaceHome, { props: { route: 'discover' } })
    try {
      const chip = wrapper.findAll('.chip').find((item) => item.text() === 'Data products')!
      await chip.trigger('click')
      await wrapper.get('input[type="search"]').setValue('Finance')
      await wrapper.get('.search-form').trigger('submit')
      expect(wrapper.emitted('navigate')?.[0]).toEqual(['search?q=Finance&type=data-products'])
      await chip.trigger('click')
      await wrapper.get('.search-form').trigger('submit')
      expect(wrapper.emitted('navigate')?.[1]).toEqual(['search?q=Finance'])
    } finally {
      wrapper.unmount()
    }
  })

  it('submits the existing scoped search through the visible hero button without navigating for an empty query', async () => {
    // The new affordance invokes the same form submission and preserves existing empty-query behavior.
    const wrapper = mount(MarketplaceHome, {
      props: { route: 'discover' },
      attachTo: document.body,
    })
    try {
      await flushPromises()
      const button = wrapper.get('.hero-search-button').element as HTMLButtonElement
      button.click()
      expect(wrapper.emitted('navigate')).toBeUndefined()
      await chooseSelectOption(wrapper, 'search-scope', 'Data products')
      await wrapper.get('#marketplace-search').setValue('  Customer & Policy  ')
      button.click()
      await flushPromises()
      expect(wrapper.emitted('navigate')?.[0]).toEqual([
        'search?q=Customer+%26+Policy&type=data-products',
      ])
    } finally {
      wrapper.unmount()
    }
  })

  it('adds the rounded icon badge only to the purpose card', () => {
    const wrapper = mount(MarketplaceHome, { props: { route: 'discover' } })
    expect(wrapper.findAll('.feature-icon')).toHaveLength(1)
    expect(wrapper.get('.purpose-panel .feature-icon use').attributes('href')).toMatch(/#leaf$/)
    expect(wrapper.get('.purpose-panel h2').text()).toBe('Trusted data for a brighter tomorrow')
    expect(wrapper.get('.hero-brand').text()).toBe('Discover. Govern.Share. Reuse.')
  })

  it('shows the editorial marketplace proposition, benefits, and four discovery routes', async () => {
    const wrapper = mount(MarketplaceHome, { props: { route: 'discover' } })
    await flushPromises()
    expect(wrapper.get('h1').text()).toBe('Discover trusted data')
    const breadcrumb = wrapper.get('nav[aria-label="Breadcrumb"]')
    expect(breadcrumb.attributes('data-breadcrumb-placement')).toBe('integrated')
    expect(breadcrumb.get('[aria-current="page"]').text()).toBe('Home')
    expect(breadcrumb.find('.app-breadcrumb__home').exists()).toBe(true)
    expect(wrapper.find('.greeting').exists()).toBe(false)
    expect(wrapper.get('.marketplace-feature__eyebrow').text()).toBe('Turn data into opportunity')
    expect(wrapper.get('.marketplace-feature__title').text().replace(/\s+/g, ' ').trim()).toBe(
      'Trusted data for a brighter tomorrow',
    )
    expect(wrapper.get('.marketplace-feature__text').text()).toContain(
      'Explore governed data products',
    )
    expect(wrapper.findAll('.value-strip__item')).toHaveLength(4)
    expect(wrapper.findAll('.value-strip__item h3').map((element) => element.text())).toEqual([
      'Trusted & governed',
      'Collaborate easily',
      'Create value',
      'A more sustainable future',
    ])
    // Put discovery choices before the supporting Marketplace benefits in reading and keyboard order.
    const sections = wrapper.findAll('.welcome-main section')
    expect(sections.map((section) => section.classes()[0])).toEqual([
      'marketplace-feature',
      'start-exploring',
      'value-strip',
    ])
    expect(wrapper.findAll('.explore-card')).toHaveLength(4)
    expect(wrapper.findAll('.explore-card__title').map((element) => element.text())).toEqual([
      'Data products',
      'Data domains',
      'Business terms',
      'Use cases',
    ])
    expect(wrapper.findAll('.explore-card').map((link) => link.attributes('href'))).toEqual([
      '#products',
      '#domains',
      '#glossary',
      '#use-cases',
    ])
    expect(wrapper.find('.catalogue-section').exists()).toBe(false)
    expect(wrapper.findAll('.activity-entry')).toHaveLength(5)
    await wrapper.get('.marketplace-feature__cta').trigger('click')
    for (const link of wrapper.findAll('.explore-card')) await link.trigger('click')
    expect(wrapper.emitted('navigate')).toEqual([
      ['products'],
      ['products'],
      ['domains'],
      ['glossary'],
      ['use-cases'],
    ])
  })

  it('opens the live Data Domain catalogue from the purpose dialog', async () => {
    const wrapper = mount(MarketplaceHome, { props: { route: 'discover' } })
    try {
      await wrapper.get('.purpose-panel button').trigger('click')
      const dialog = wrapper.get<HTMLDialogElement>('dialog')
      expect(dialog.element.open).toBe(true)
      const browse = dialog.get('.dialog-actions a')
      expect(browse.attributes('href')).toBe('#domains')
      await browse.trigger('click')
      expect(wrapper.emitted('navigate')).toEqual([['domains']])
      expect(dialog.element.open).toBe(false)
    } finally {
      wrapper.unmount()
    }
  })

  it('loads browse records only when opening a legacy domain or product detail', async () => {
    const wrapper = mount(MarketplaceHome, { props: { route: 'discover' } })
    await flushPromises()
    expect(
      vi
        .mocked(globalThis.fetch)
        .mock.calls.some(
          ([url]) =>
            String(url).startsWith('/api/domains') || String(url).startsWith('/api/data-products'),
        ),
    ).toBe(false)

    await wrapper.setProps({ route: 'domain/7' })
    await flushPromises()
    expect(wrapper.get('h1').text()).toBe('Reporting')
    expect(
      vi
        .mocked(globalThis.fetch)
        .mock.calls.some(([url]) => String(url).startsWith('/api/domains')),
    ).toBe(true)
    expect(
      vi
        .mocked(globalThis.fetch)
        .mock.calls.some(([url]) => String(url).startsWith('/api/data-products')),
    ).toBe(true)
  })

  it('renders at most six recent API activities and keeps View all unchanged', async () => {
    const recent = [
      { ...activities[0], entity_type: 'domain', entity_id: 7, entity_name: 'Reporting' },
      {
        ...activities[1],
        entity_type: 'glossary',
        entity_id: 8,
        entity_name: 'Reporting glossary',
      },
      {
        ...activities[2],
        entity_type: 'business_term',
        entity_id: 9,
        entity_name: 'Revenue',
        glossary_id: 8,
      },
      ...activities.slice(3),
      { ...activities[0], id: 6, entity_name: 'Sixth activity' },
      { ...activities[0], id: 7, entity_name: 'Seventh activity' },
    ]
    vi.stubGlobal(
      'fetch',
      vi
        .fn()
        .mockImplementation((url: string) =>
          Promise.resolve(
            response(
              url.startsWith('/api/marketplace-activities')
                ? recent
                : url.startsWith('/api/domains')
                  ? domains
                  : products,
            ),
          ),
        ),
    )
    const wrapper = mount(MarketplaceHome, { props: { route: 'discover' } })
    expect(wrapper.get('.activity-panel [role="status"]').text()).toBe('Loading recent activity...')
    await flushPromises()
    expect(wrapper.findAll('.activity-panel .activity-entry')).toHaveLength(6)
    expect(wrapper.findAll('.activity-panel .activity-entry a').map((link) => link.text())).toEqual(
      recent.slice(0, 6).map((entry) => entry.entity_name),
    )
    expect(
      wrapper.findAll('.activity-panel .activity-entry a').map((link) => link.attributes('href')),
    ).toEqual([
      '#domains/7',
      '#glossary/8',
      '#glossary/8',
      '#products/4',
      '#products/5',
      '#products/1',
    ])
    expect(wrapper.get('.activity-panel .metadata').text()).toContain('Viewed · Just now')
    expect(wrapper.get('.activity-panel .section-heading a').attributes('href')).toBe('#activity')
    expect(
      vi
        .mocked(globalThis.fetch)
        .mock.calls.some(([url]) => url === '/api/marketplace-activities/recent'),
    ).toBe(true)
    await wrapper.get('.activity-panel .activity-entry a').trigger('click')
    expect(wrapper.emitted('navigate')).toEqual([['domains/7']])
    await wrapper.get('.activity-panel .section-heading a').trigger('click')
    expect(wrapper.emitted('navigate')?.[1]).toEqual(['activity'])
  })

  it('shows an empty recent activity state instead of sample entries', async () => {
    vi.stubGlobal(
      'fetch',
      vi
        .fn()
        .mockImplementation((url: string) =>
          Promise.resolve(
            response(
              url.startsWith('/api/marketplace-activities')
                ? []
                : url.startsWith('/api/domains')
                  ? domains
                  : products,
            ),
          ),
        ),
    )
    const wrapper = mount(MarketplaceHome, { props: { route: 'discover' } })
    await flushPromises()
    expect(wrapper.get('.activity-panel').text()).toContain('No recent activity yet.')
    expect(wrapper.find('.activity-panel .activity-entry').exists()).toBe(false)
  })

  it('shows an inline error for an invalid recent activity response', async () => {
    vi.stubGlobal(
      'fetch',
      vi
        .fn()
        .mockImplementation((url: string) =>
          Promise.resolve(
            response(
              url.startsWith('/api/marketplace-activities')
                ? { detail: 'Invalid response' }
                : url.startsWith('/api/domains')
                  ? domains
                  : products,
            ),
          ),
        ),
    )
    const wrapper = mount(MarketplaceHome, { props: { route: 'discover' } })
    await flushPromises()

    expect(wrapper.get('.activity-panel [role="alert"]').text()).toBe(
      'Recent activity could not be loaded.',
    )
    expect(wrapper.find('.activity-panel .activity-entry').exists()).toBe(false)
  })

  it('retries activity independently and refreshes when returning to discover', async () => {
    const fetch = vi
      .fn()
      .mockImplementation((url: string) =>
        Promise.resolve(
          url.startsWith('/api/marketplace-activities')
            ? response({}, 500)
            : response(url.startsWith('/api/domains') ? domains : products),
        ),
      )
    vi.stubGlobal('fetch', fetch)
    const wrapper = mount(MarketplaceHome, { props: { route: 'discover' } })
    await flushPromises()
    expect(wrapper.get('.activity-panel [role="alert"]').text()).toBe(
      'Recent activity could not be loaded.',
    )
    expect(wrapper.findAll('.explore-card')).toHaveLength(4)
    fetch.mockImplementation((url: string) =>
      Promise.resolve(
        response(
          url.startsWith('/api/marketplace-activities')
            ? activities
            : url.startsWith('/api/domains')
              ? domains
              : products,
        ),
      ),
    )
    await wrapper.get('.activity-panel button').trigger('click')
    await flushPromises()
    expect(wrapper.findAll('.activity-panel .activity-entry')).toHaveLength(5)
    await wrapper.setProps({ route: 'product/1' })
    await wrapper.setProps({ route: 'discover' })
    await flushPromises()
    expect(
      fetch.mock.calls.filter(([url]) => url === '/api/marketplace-activities/recent'),
    ).toHaveLength(3)
  })

  it('keeps deleted entities visible without linking to a missing record', async () => {
    vi.stubGlobal(
      'fetch',
      vi
        .fn()
        .mockImplementation((url: string) =>
          Promise.resolve(
            response(
              url.startsWith('/api/marketplace-activities')
                ? [{ ...activities[0], entity_name: null }]
                : url.startsWith('/api/domains')
                  ? domains
                  : products,
            ),
          ),
        ),
    )
    const wrapper = mount(MarketplaceHome, { props: { route: 'discover' } })
    await flushPromises()
    expect(wrapper.get('.activity-panel .activity-entry').text()).toContain('Data product #1')
    expect(wrapper.find('.activity-panel .activity-entry a').exists()).toBe(false)
  })

  it.each(['click', 'keyboard'] as const)(
    'opens scoped suggestions by %s and submits full searches separately',
    async (interaction) => {
      const fetch = vi
        .fn()
        .mockImplementation((url: string) =>
          Promise.resolve(
            response(
              url.startsWith('/api/search')
                ? suggestionResponse.results
                : url.startsWith('/api/marketplace-activities')
                  ? activities
                  : url.startsWith('/api/domains')
                    ? domains
                    : products,
            ),
          ),
        )
      vi.stubGlobal('fetch', fetch)
      const wrapper = mount(MarketplaceHome, { props: { route: 'discover' } })
      await flushPromises()
      expect(wrapper.findAll('.chip').map((chip) => chip.text())).toEqual([
        'Data assets',
        'Data products',
        'Business terms',
        'Critical data elements',
        'Domains',
        'Use cases',
        'Glossaries',
        'Owners',
        'Logical Data Models',
        'Logical Entities',
        'Logical Attributes',
        'Business Rules',
      ])
      // Choosing a scoped suggestion still opens that entity directly.
      await chooseSelectOption(wrapper, 'search-scope', 'Data products')
      await wrapper.get('input[type="search"]').setValue('')
      await wrapper.get('input[type="search"]').setValue('Finance')
      await vi.waitFor(() => expect(wrapper.find('.search-suggestion').exists()).toBe(true))
      expect(wrapper.get('.search-suggestion').text()).toContain('Finance Reporting')
      expect(
        fetch.mock.calls.some(([url]) =>
          String(url).startsWith('/api/search/suggestions?q=Finance'),
        ),
      ).toBe(true)
      expect(
        fetch.mock.calls.some(([url]) => String(url).includes('entity_type=data_product')),
      ).toBe(true)
      if (interaction === 'keyboard') {
        // Enter on a highlighted suggestion opens the entity instead of submitting full search.
        await wrapper.get('input[type="search"]').trigger('keydown', { key: 'ArrowDown' })
        await wrapper.get('input[type="search"]').trigger('keydown', { key: 'Enter' })
      } else await wrapper.get('.search-suggestion').trigger('click')
      expect(wrapper.emitted('navigate')?.[0]).toEqual(['products/8'])
      wrapper.unmount()

      const searchWrapper = mount(MarketplaceHome, { props: { route: 'discover' } })
      await flushPromises()
      await searchWrapper.get('input[type="search"]').setValue('Finance')
      await vi.waitFor(() => expect(searchWrapper.find('.search-suggestion').exists()).toBe(true))
      await searchWrapper.get('.search-form').trigger('submit')
      expect(searchWrapper.emitted('navigate')?.[0]).toEqual(['search?q=Finance'])
    },
  )
})
