import { dataProductPageFixture } from '../../testUtils'
import { flushPromises, mount } from '@vue/test-utils'
import { afterEach, describe, expect, it, vi } from 'vitest'
import DomainConsumerDetail from './DomainConsumerDetail.vue'
import { setAnonymousVisitor } from '../../services/accessState'

afterEach(() => {
  vi.unstubAllGlobals()
  setAnonymousVisitor(false)
})

it('opens the shared Asset browser for the Domain and all descendant levels only', async () => {
  // Unordered hierarchy rows must include grandchildren without including siblings or unrelated branches.
  const root = {
    id: 10,
    name: 'International',
    description: 'International data',
    functional_owner_id: 1,
    parent_domain_id: null,
  }
  const hierarchy = [
    { ...root, id: 12, name: 'Belgium retail', parent_domain_id: 11 },
    { ...root, id: 20, name: 'Other' },
    { ...root, id: 11, name: 'Belgium', parent_domain_id: 10 },
    root,
  ]
  const requests: URL[] = []
  let hierarchyFails = false
  vi.stubGlobal(
    'fetch',
    vi.fn((input: RequestInfo | URL) => {
      const url = new URL(String(input), 'http://localhost')
      requests.push(url)
      const body =
        url.pathname === '/api/domains/10'
          ? root
          : url.pathname === '/api/domains'
            ? hierarchy
            : url.pathname === '/api/data-products/discovery'
              ? dataProductPageFixture([])
              : ['/api/assets/source-types', '/api/glossaries'].includes(url.pathname)
                ? []
                : { items: [], total: 0, summary: null }
      return Promise.resolve(
        new Response(JSON.stringify(body), {
          status: url.pathname === '/api/domains' && hierarchyFails ? 503 : 200,
        }),
      )
    }),
  )
  const wrapper = mount(DomainConsumerDetail, { props: { domainId: 10 } })
  await flushPromises()
  expect(requests.some((url) => url.pathname === '/api/data-quality/overview')).toBe(false)
  await wrapper.get('#domain-tab-data-assets').trigger('click')
  await vi.dynamicImportSettled()
  await flushPromises()
  const panel = wrapper.get('#domain-panel-data-assets')
  expect(panel.find('.assets-browse').exists()).toBe(true)
  expect(wrapper.findAll('.entity-hero--bleed')).toHaveLength(1)
  expect(wrapper.emitted('navigate')?.slice(-1)[0]).toEqual(['domains/10?tab=data-assets'])
  const assetReads = requests.filter((url) => url.pathname === '/api/data-quality/overview')
  expect(assetReads).toHaveLength(1)
  expect(
    assetReads[0]?.searchParams
      .getAll('data_domain_ids')
      .map(Number)
      .sort((a, b) => a - b),
  ).toEqual([10, 11, 12])
  await wrapper.setProps({ routeQuery: 'tab=data-assets' })
  expect(wrapper.get('#domain-tab-data-assets').attributes('aria-selected')).toBe('true')
  wrapper.unmount()

  // A hierarchy failure keeps the Asset tab recoverable and never sends an unscoped read.
  hierarchyFails = true
  const failed = mount(DomainConsumerDetail, {
    props: { domainId: 10, routeQuery: 'tab=data-assets' },
  })
  await flushPromises()
  expect(failed.find('#domain-panel-data-assets [role="alert"]').exists()).toBe(true)
  expect(failed.find('.assets-browse').exists()).toBe(false)
  expect(requests.filter((url) => url.pathname === '/api/data-quality/overview')).toHaveLength(1)
  hierarchyFails = false
  await failed.get('#domain-panel-data-assets button').trigger('click')
  await flushPromises()
  expect(failed.find('.assets-browse').exists()).toBe(true)
  failed.unmount()
})

it('lets anonymous visitors browse subdomains and stewards without management controls', async () => {
  setAnonymousVisitor(true)
  const parent = {
    id: 10,
    name: 'International',
    description: 'International data',
    functional_owner_id: 1,
    parent_domain_id: null,
  }
  const child = { ...parent, id: 11, name: 'Belgium', parent_domain_id: 10 }
  const responses: Record<string, unknown> = {
    '/api/public/domains': [parent, child],
    '/api/public/domains/10': parent,
    '/api/public/data-products/discovery': dataProductPageFixture([]),
    '/api/public/users/identities': [
      { id: 1, firstname: 'Domain', lastname: 'Owner', username: 'owner' },
    ],
    '/api/public/domains/10/stewards': {
      domain_owner: { id: 1, display_name: 'Domain Owner', email: 'owner@example.test' },
      assignments: [
        {
          id: 2,
          role: 'DATA_STEWARD',
          created_at: '2026-10-01T00:00:00Z',
          user: { id: 2, display_name: 'Data Steward', email: 'steward@example.test' },
        },
      ],
      permissions: { can_manage_stewards: false },
    },
  }
  const fetch = vi.fn(async (input: RequestInfo | URL) => {
    const path = new URL(String(input), 'http://localhost').pathname
    return new Response(JSON.stringify(responses[path] ?? []))
  })
  vi.stubGlobal('fetch', fetch)
  const wrapper = mount(DomainConsumerDetail, { props: { domainId: parent.id } })
  await flushPromises()
  expect(wrapper.get('[aria-labelledby="domain-subdomains-title"]').text()).toContain('Belgium')
  expect(wrapper.text()).toContain('Domain Owner')
  expect(wrapper.text()).toContain('Data Steward')
  await wrapper.get('#domain-tab-subdomains').trigger('click')
  await vi.dynamicImportSettled()
  await flushPromises()
  const subdomains = wrapper.get('#domain-panel-subdomains')
  expect(subdomains.get('tbody').text()).toContain('Belgium')
  expect(subdomains.find('.actions-cell').exists()).toBe(false)
  expect(subdomains.text()).not.toContain('Add new subdomain')
  await wrapper.get('#domain-tab-stewards').trigger('click')
  const stewards = wrapper.get('#domain-panel-stewards')
  expect(stewards.text()).toContain('Domain Owner')
  expect(stewards.text()).toContain('Data Steward')
  expect(stewards.text()).not.toMatch(/Add steward|Remove/)
  expect(wrapper.find('#domain-tab-activity').exists()).toBe(false)
  expect(wrapper.find('#domain-tab-data-issues').exists()).toBe(false)
  expect(fetch.mock.calls.every(([input]) => String(input).startsWith('/api/public/'))).toBe(true)
  wrapper.unmount()
})

it('links International to its eight countries and each country back to its parent', async () => {
  const international = {
    id: 21,
    name: 'International',
    description: 'Existing international scope',
    functional_owner_id: 1,
    parent_domain_id: null,
  }
  const countries = [
    'Belgium',
    'Czechia',
    'Greece',
    'Hungary',
    'Poland',
    'Romania',
    'Slovakia',
    'Spain',
  ].map((name, index) => ({
    ...international,
    id: 50 + index,
    name,
    parent_domain_id: international.id,
  }))
  const unrelated = { ...international, id: 99, name: 'Finance' }
  vi.stubGlobal(
    'fetch',
    vi.fn(async (input: RequestInfo | URL) => {
      const path = new URL(String(input), 'http://localhost').pathname
      const domains = [international, ...countries, unrelated]
      const body =
        path === '/api/domains'
          ? domains
          : /^\/api\/domains\/\d+$/.test(path)
            ? domains.find((item) => item.id === Number(path.split('/').pop()))
            : path === '/api/data-products/discovery'
              ? dataProductPageFixture([])
              : []
      return new Response(JSON.stringify(body))
    }),
  )
  const wrapper = mount(DomainConsumerDetail, { props: { domainId: international.id } })
  await flushPromises()
  const links = wrapper.get('[aria-labelledby="domain-subdomains-title"]').findAll('a')
  expect(links.map((link) => link.get('strong').text())).toEqual(
    countries.map((country) => country.name),
  )
  expect(links.map((link) => link.attributes('href'))).toEqual(
    countries.map((country) => `#domains/${country.id}`),
  )
  expect(wrapper.find('a[href="#domains/99"]').exists()).toBe(false)
  await wrapper.get('#domain-tab-subdomains').trigger('click')
  await vi.dynamicImportSettled()
  await flushPromises()
  const subdomains = wrapper.get('#domain-panel-subdomains')
  expect(subdomains.findAll('tbody tr')).toHaveLength(8)
  expect(subdomains.find('a[href="#domains/99"]').exists()).toBe(false)
  expect(subdomains.find('.actions-cell').exists()).toBe(false)
  await wrapper.setProps({ domainId: countries[0].id })
  await flushPromises()
  expect(wrapper.get('.domain-information-card a[href="#domains/21"]').text()).toBe('International')
  expect(wrapper.get('[aria-labelledby="domain-subdomains-title"]').text()).toContain(
    'No subdomains have been added to this domain.',
  )
  wrapper.unmount()
})

it('reports hierarchy lookup failures and supports retry without hiding domain content', async () => {
  let hierarchyFailed = true
  vi.stubGlobal(
    'fetch',
    vi.fn(async (input: RequestInfo | URL) => {
      const path = new URL(String(input), 'http://localhost').pathname
      if (path === '/api/domains' && hierarchyFailed) throw new Error('Unavailable')
      return new Response(
        JSON.stringify(
          path === '/api/domains/7'
            ? { id: 7, name: 'Risk', description: 'Retained scope', functional_owner_id: 1 }
            : path === '/api/data-products/discovery'
              ? dataProductPageFixture([])
              : [],
        ),
      )
    }),
  )
  const wrapper = mount(DomainConsumerDetail, { props: { domainId: 7 } })
  await flushPromises()
  expect(wrapper.get('.about-domain-card').text()).toContain('Retained scope')
  const hierarchy = wrapper.get('[aria-labelledby="domain-subdomains-title"]')
  expect(hierarchy.get('[role="alert"]').text()).toContain('could not be loaded')
  hierarchyFailed = false
  await hierarchy.get('button').trigger('click')
  await flushPromises()
  expect(wrapper.get('[aria-labelledby="domain-subdomains-title"]').text()).toContain(
    'No subdomains have been added to this domain.',
  )
  wrapper.unmount()
})

describe('DomainConsumerDetail', () => {
  it('loads real domain details without administration controls', async () => {
    const responses: Record<string, unknown> = {
      '/api/domains/7': {
        id: 7,
        name: 'Risk',
        description: 'Real risk data',
        functional_owner_id: 1,
        icon: 'shield',
      },
      '/api/domains': [{ id: 7, name: 'Risk', functional_owner_id: 1 }],
      '/api/tags': { items: [], total: 0, offset: 0, limit: 100 },
      '/api/critical-data-elements': { items: [], total: 0, offset: 0, limit: 100 },
      '/api/data-products/discovery': dataProductPageFixture(
        [
          {
            id: 3,
            name: 'Risk Signals',
            definition: 'Actual risk signals',
            icon: 'shield',
            domain_id: 7,
            last_updated: '2026-10-01T00:00:00Z',
          },
          {
            id: 4,
            name: 'Other Domain Product',
            definition: 'Not related',
            icon: 'database',
            domain_id: 8,
            last_updated: '2026-10-02T00:00:00Z',
          },
        ].filter((product) => product.domain_id === 7),
      ),
      '/api/glossaries': [{ id: 11, name: 'Risk terms', domain_id: 7 }],
      '/api/business-terms': [
        // Domain readers see the published lifecycle state supplied by the catalogue API.
        {
          id: 12,
          name: 'Risk exposure',
          definition: 'Measured risk exposure',
          glossary_id: 11,
          status: 'published',
        },
      ],
      '/api/domains/7/stewards': {
        domain_owner: { id: 1, display_name: 'Domain Owner', email: 'owner@example.test' },
        assignments: [
          {
            id: 2,
            role: 'DATA_STEWARD',
            created_at: '2026-10-01T00:00:00Z',
            user: { id: 2, display_name: 'Data Steward', email: 'steward@example.test' },
          },
        ],
        permissions: { can_manage_stewards: false },
      },
      '/api/marketplace-activities/recent': [],
      '/api/data-issues': { items: [], total: 0, offset: 0, limit: 25 },
      '/api/data-issues/summary': {
        total: 0,
        unassigned: 0,
        overdue: 0,
        awaiting_verification: 0,
        by_status: {},
        by_closure_outcome: {},
      },
      '/api/data-issues/filter-options': { domains: [], owners: [] },
    }
    const fetch = vi.fn((input: RequestInfo | URL) => {
      const path = new URL(String(input), 'http://localhost').pathname
      return Promise.resolve(
        new Response(JSON.stringify(responses[path] ?? []), {
          headers: { 'Content-Type': 'application/json' },
        }),
      )
    })
    vi.stubGlobal('fetch', fetch)
    const wrapper = mount(DomainConsumerDetail, { props: { domainId: 7 } })
    expect(wrapper.get('[role="status"]').text()).toBe('Loading domain...')
    await flushPromises()
    expect(wrapper.get('h1').text()).toBe('Risk')
    // Domain identity uses the same full-width, integrated breadcrumb shell as Asset details.
    const hero = wrapper.get('.entity-hero--bleed')
    expect(hero.attributes('data-hero-family')).toBe('domain')
    expect(hero.attributes('data-entity-emphasis')).toBe('detail')
    expect(hero.attributes('data-hero-variant')).toBe('neutral')
    expect(hero.attributes('data-hero-size')).toBe('compact')
    expect(hero.get('.entity-hero-icon').attributes('data-entity-type')).toBe('data_domain')
    expect(hero.find('.app-breadcrumb--overlay').exists()).toBe(true)
    expect(hero.find('.entity-hero--embedded').exists()).toBe(true)
    expect(wrapper.classes()).not.toContain('container')
    // The description remains available in About without lengthening the compact identity hero.
    expect(hero.text()).not.toContain('Real risk data')
    expect(hero.find('.page-header__description').exists()).toBe(false)
    expect(wrapper.get('.about-domain-card').text()).toContain('Real risk data')
    expect(wrapper.text()).toContain('Domain Owner')
    expect(hero.get('.domain-detail-owner .owner-avatar--small').text()).toBe('DO')
    expect(wrapper.text()).toContain('Risk Signals')
    expect(wrapper.text()).not.toContain('Other Domain Product')
    expect(wrapper.text()).toContain('Risk exposure')
    expect(wrapper.text()).toContain('Data Steward')
    expect(wrapper.text()).not.toMatch(/Create|Edit|Delete/)
    expect(wrapper.get('a[href="#domains"]').text()).toBe('Domains')
    expect(
      wrapper
        .findAll('.domain-detail-tabs button')
        .every((tab) => tab.classes().includes('domain-detail-tab')),
    ).toBe(true)
    const overviewMain = wrapper.get('.domain-detail-main')
    expect(overviewMain.element.tagName).toBe('DIV')
    expect(overviewMain.find('.domain-stats').exists()).toBe(true)
    expect(overviewMain.find('.about-domain-card').exists()).toBe(true)
    expect(overviewMain.find('.domain-discovery-grid').exists()).toBe(true)
    expect(wrapper.find('.domain-guidance-card').exists()).toBe(false)
    expect(wrapper.get('.domain-detail-layout').element.firstElementChild).toBe(
      overviewMain.element,
    )
    expect(wrapper.text()).not.toContain('Related use cases')

    await wrapper.get('#domain-tab-business-terms').trigger('click')
    await vi.dynamicImportSettled()
    await flushPromises()
    expect(wrapper.get('#domain-panel-business-terms').text()).toContain('Risk exposure')
    expect(wrapper.get('#domain-panel-business-terms tbody').text()).toContain('Risk exposure')
    expect(wrapper.emitted('navigate')?.slice(-1)[0]).toEqual(['domains/7?tab=business-terms'])
    // Catalogue tabs share one keyboard entry point and restore their matching panel.
    await wrapper.get('#domain-tab-business-terms').trigger('keydown', { key: 'End' })
    expect(wrapper.get('[role="tab"][aria-selected="true"]').text()).toBe('Activity')
    expect(wrapper.emitted('navigate')?.slice(-1)[0]).toEqual(['domains/7?tab=activity'])
    await wrapper.get('#domain-tab-activity').trigger('keydown', { key: 'ArrowRight' })
    expect(wrapper.get('#domain-tab-overview').attributes('tabindex')).toBe('0')
    expect(wrapper.emitted('navigate')?.slice(-1)[0]).toEqual(['domains/7'])
    expect(wrapper.findAll('[role="tab"][tabindex="0"]')).toHaveLength(1)
    expect(wrapper.get('[role="tabpanel"]').attributes('aria-labelledby')).toBe(
      'domain-tab-overview',
    )

    // The shared issue list uses this Domain as a fixed API scope without a removable Domain filter.
    await wrapper.get('#domain-tab-data-issues').trigger('click')
    await vi.dynamicImportSettled()
    await flushPromises()
    const issuesPanel = wrapper.get('#domain-panel-data-issues')
    expect(wrapper.emitted('navigate')?.slice(-1)[0]).toEqual(['domains/7?tab=data-issues'])
    expect(issuesPanel.text()).toContain('Risk')
    expect(issuesPanel.find('#issues-domains').exists()).toBe(false)
    const issueRequests = fetch.mock.calls
      .map(([input]) => String(input))
      .filter((url) => /\/api\/data-issues(?:\?|\/summary\?)/.test(url))
    expect(issueRequests.length).toBeGreaterThan(0)
    expect(
      issueRequests.every(
        (url) =>
          new URL(url, 'http://localhost').searchParams.getAll('data_domain_ids').join() === '7',
      ),
    ).toBe(true)
  })
})

it('restores available tab queries without refetching and preserves other URL parameters', async () => {
  const domain = { id: 7, name: 'Risk', parent_domain_id: null, functional_owner_id: null }
  const responses: Record<string, unknown> = {
    '/api/domains/7': domain,
    '/api/domains': [domain],
    '/api/data-products/discovery': dataProductPageFixture([]),
    '/api/glossaries': [],
    '/api/domains/7/stewards': {
      domain_owner: null,
      assignments: [],
      permissions: { can_manage_stewards: false },
    },
    '/api/marketplace-activities/recent': [],
    '/api/tags': { items: [], total: 0, offset: 0, limit: 100 },
    '/api/critical-data-elements': { items: [], total: 0, offset: 0, limit: 100 },
  }
  const fetch = vi.fn(async (input: RequestInfo | URL) => {
    const path = new URL(String(input), 'http://localhost').pathname
    if (!(path in responses)) throw new Error(`Missing Domain fixture: ${path}`)
    return Response.json(responses[path])
  })
  vi.stubGlobal('fetch', fetch)
  const wrapper = mount(DomainConsumerDetail, {
    props: { domainId: 7, routeQuery: 'context=kept&tab=business-terms' },
  })
  try {
    await flushPromises()
    await vi.dynamicImportSettled()
    await flushPromises()
    expect(wrapper.get('#domain-tab-business-terms').attributes('aria-selected')).toBe('true')
    expect(wrapper.find('#domain-panel-business-terms').exists()).toBe(true)
    await wrapper.setProps({ routeQuery: 'context=kept&tab=data-products' })
    expect(wrapper.find('#domain-panel-data-products').exists()).toBe(true)
    await wrapper.setProps({ routeQuery: 'context=kept&tab=business-terms' })
    expect(wrapper.find('#domain-panel-business-terms').exists()).toBe(true)
    expect(
      fetch.mock.calls.filter(
        ([input]) => new URL(String(input), 'http://localhost').pathname === '/api/domains/7',
      ),
    ).toHaveLength(1)
    await wrapper.get('#domain-tab-overview').trigger('click')
    expect(wrapper.emitted('navigate')?.slice(-1)[0]).toEqual(['domains/7?context=kept'])
    await wrapper.setProps({ routeQuery: 'context=kept' })
    await wrapper.get('#domain-tab-business-terms').trigger('click')
    expect(wrapper.emitted('navigate')?.slice(-1)[0]).toEqual([
      'domains/7?context=kept&tab=business-terms',
    ])
    await wrapper.setProps({ routeQuery: 'tab=unknown' })
    expect(wrapper.find('#domain-panel-overview').exists()).toBe(true)
    setAnonymousVisitor(true)
    await wrapper.setProps({ routeQuery: 'tab=data-issues' })
    expect(wrapper.find('#domain-panel-overview').exists()).toBe(true)
    expect(wrapper.find('#domain-panel-data-issues').exists()).toBe(false)
  } finally {
    wrapper.unmount()
  }
})

it('cancels glossary term drains when the selected Domain changes', async () => {
  // Domain navigation reuses this view, so the previous Domain's term work needs its own cancellation boundary.
  const signals: AbortSignal[] = []
  vi.stubGlobal(
    'fetch',
    vi.fn(async (input: RequestInfo | URL, options?: RequestInit) => {
      const path = new URL(String(input), 'http://localhost').pathname
      let body: unknown = []
      if (/\/api\/domains\/[78]$/.test(path))
        body = {
          id: Number(path.split('/').pop()),
          name: 'Domain',
          description: '',
          functional_owner_id: 1,
        }
      if (path === '/api/glossaries')
        body = [
          { id: 11, domain_id: 7 },
          { id: 12, domain_id: 8 },
        ]
      if (path === '/api/data-products/discovery') body = dataProductPageFixture([])
      if (path === '/api/business-terms' && options?.signal instanceof AbortSignal)
        signals.push(options.signal)
      return new Response(JSON.stringify(body))
    }),
  )
  const wrapper = mount(DomainConsumerDetail, { props: { domainId: 7 } })
  await flushPromises()
  expect(signals).toHaveLength(1)
  expect(signals[0].aborted).toBe(false)
  await wrapper.setProps({ domainId: 8 })
  await flushPromises()
  expect(signals[0].aborted).toBe(true)
  expect(signals).toHaveLength(2)
  wrapper.unmount()
  expect(signals[1].aborted).toBe(true)
})
