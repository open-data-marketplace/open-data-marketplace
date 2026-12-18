import { flushPromises, mount } from '@vue/test-utils'
import { afterEach, describe, expect, it, vi } from 'vitest'
import { setAnonymousVisitor } from '../../services/accessState'
import DataAssetsOverview from './DataAssetsOverview.vue'

afterEach(() => {
  vi.useRealTimers()
  setAnonymousVisitor(false)
  vi.unstubAllGlobals()
  localStorage.removeItem('marketplace.view.assets')
  // URL-restoration cases must not leave another test's filters active in the catalogue.
  window.history.replaceState(null, '', '#assets')
  sessionStorage.removeItem('marketplace.view-return:anonymous:assets')
})

it('reuses Domain choices, restores no-Domain selection and safely combines assigned and unassigned scopes', async () => {
  // No data domain is a real server filter, and a quality outage cannot fall back to an unfiltered list.
  window.history.replaceState(null, '', '#assets?domain=unassigned')
  const urls: URL[] = []
  let fail = false
  const domains = [
    { id: 10, name: 'International', parent_domain_id: null },
    { id: 11, name: 'Belgium', parent_domain_id: 10 },
  ]
  vi.stubGlobal(
    'fetch',
    vi.fn((input: RequestInfo | URL) => {
      const url = new URL(String(input), 'http://localhost')
      urls.push(url)
      const inventory = url.pathname === '/api/data-quality/overview'
      const body =
        url.pathname === '/api/domains'
          ? domains
          : url.pathname === '/api/assets/source-types'
            ? []
            : { items: [], total: inventory ? 26 : 0, summary: null }
      return Promise.resolve(
        new Response(JSON.stringify(body), { status: inventory && fail ? 503 : 200 }),
      )
    }),
  )
  const wrapper = mount(DataAssetsOverview, { global: { stubs: { Teleport: true } } })
  await flushPromises()
  const first = urls.find((url) => url.pathname === '/api/data-quality/overview')
  expect(first?.searchParams.get('include_unassigned_domains')).toBe('true')
  await wrapper.get('#assets-domain-filter-trigger').trigger('click')
  expect(wrapper.text()).toContain('No data domain')
  await wrapper.get('input[value="10"]').setValue(true)
  await flushPromises()
  const mixed = urls.filter((url) => url.pathname === '/api/data-quality/overview').slice(-1)[0]
  expect(mixed?.searchParams.getAll('data_domain_ids')).toEqual(['10'])
  expect(mixed?.searchParams.get('include_unassigned_domains')).toBe('true')
  expect(location.hash).toContain('domain=10')
  await wrapper.get('.metadata-pagination button:last-child').trigger('click')
  await flushPromises()
  expect(
    urls
      .filter((url) => url.pathname === '/api/data-quality/overview')
      .slice(-1)[0]
      ?.searchParams.get('offset'),
  ).toBe('25')
  fail = true
  await wrapper.get('input[name="asset-status"][value="active"]').setValue(true)
  await flushPromises()
  expect(wrapper.get('[role="alert"]').text()).toContain('selected domains')
  expect(urls.some((url) => url.pathname === '/api/assets')).toBe(false)
  fail = false
  await wrapper.get('.assets-browse__retry').trigger('click')
  await flushPromises()
  await wrapper.get('.marketplace-filter-panel__clear').trigger('click')
  await flushPromises()
  const cleared = urls.filter((url) => url.pathname === '/api/data-quality/overview').slice(-1)[0]
  expect(cleared?.searchParams.has('include_unassigned_domains')).toBe(false)
  expect(cleared?.searchParams.has('data_domain_ids')).toBe(false)
  wrapper.unmount()
  window.history.replaceState(null, '', '#assets')
})

it('offers only subdomains within an owning Domain and hides the picker for a leaf Domain', async () => {
  // Subdomain choices narrow the fixed owning scope; neither its root nor unassigned/global choices are offered.
  const urls: URL[] = []
  vi.stubGlobal(
    'fetch',
    vi.fn((input: RequestInfo | URL) => {
      const url = new URL(String(input), 'http://localhost')
      urls.push(url)
      return Promise.resolve(
        new Response(
          JSON.stringify(
            url.pathname === '/api/assets/source-types'
              ? []
              : { items: [], total: 0, summary: null },
          ),
        ),
      )
    }),
  )
  const wrapper = mount(DataAssetsOverview, {
    props: {
      embedded: true,
      domainIds: [10, 11, 12],
      filterDomains: [
        {
          id: 11,
          name: 'Belgium',
          description: '',
          icon: null,
          functional_owner_id: 1,
          parent_domain_id: 10,
        },
        {
          id: 12,
          name: 'Retail',
          description: '',
          icon: null,
          functional_owner_id: 1,
          parent_domain_id: 11,
        },
        {
          id: 20,
          name: 'Outside',
          description: '',
          icon: null,
          functional_owner_id: 1,
          parent_domain_id: null,
        },
      ],
    },
    global: { stubs: { Teleport: true } },
  })
  await flushPromises()
  await wrapper.get('#assets-domain-filter-trigger').trigger('click')
  expect(wrapper.find('input[value="unassigned"]').exists()).toBe(false)
  expect(wrapper.find('input[value="10"]').exists()).toBe(false)
  expect(wrapper.find('input[value="20"]').exists()).toBe(false)
  expect(wrapper.find('.filter-tree__notice').exists()).toBe(false)
  await wrapper.get('input[value="11"]').setValue(true)
  await flushPromises()
  expect(
    urls
      .filter((url) => url.pathname === '/api/data-quality/overview')
      .slice(-1)[0]
      ?.searchParams.getAll('data_domain_ids'),
  ).toEqual(['11'])
  await wrapper.get('.marketplace-filter-panel__clear').trigger('click')
  await flushPromises()
  expect(
    urls
      .filter((url) => url.pathname === '/api/data-quality/overview')
      .slice(-1)[0]
      ?.searchParams.getAll('data_domain_ids'),
  ).toEqual(['10', '11', '12'])
  await wrapper.setProps({ domainIds: [12], filterDomains: [] })
  await flushPromises()
  expect(wrapper.find('#assets-domain-filter-trigger').exists()).toBe(false)
  expect(
    urls
      .filter((url) => url.pathname === '/api/data-quality/overview')
      .every((url) => !url.searchParams.has('include_unassigned_domains')),
  ).toBe(true)
  wrapper.unmount()
})

it('keeps embedded Domain scope through search, filters, paging, retry and Domain changes', async () => {
  // No catalogue control or outage may widen an embedded Domain inventory to all Assets.
  const urls: URL[] = []
  let fail = false
  vi.stubGlobal(
    'fetch',
    vi.fn((input: RequestInfo | URL) => {
      const url = new URL(String(input), 'http://localhost')
      urls.push(url)
      const inventory = url.pathname === '/api/data-quality/overview'
      const body =
        url.pathname === '/api/assets/source-types'
          ? []
          : url.pathname === '/api/asset-types'
            ? { items: [{ id: 5, code: 'table', name: 'Table', asset_count: 300 }], total: 1 }
            : { items: [], total: inventory ? 26 : 0, summary: null }
      return Promise.resolve(
        new Response(JSON.stringify(body), { status: inventory && fail ? 503 : 200 }),
      )
    }),
  )
  const wrapper = mount(DataAssetsOverview, { props: { embedded: true, domainIds: [10, 11, 12] } })
  await flushPromises()
  expect(wrapper.find('.entity-hero').exists()).toBe(false)
  expect(wrapper.find('input[name="asset-type"] ~ .assets-browse__count').exists()).toBe(false)
  await wrapper.get('input[name="asset-type"][value="5"]').setValue(true)
  await flushPromises()
  await wrapper.get('.metadata-pagination button:last-child').trigger('click')
  await flushPromises()
  expect(
    urls
      .filter((url) => url.pathname === '/api/data-quality/overview')
      .slice(-1)[0]
      ?.searchParams.get('offset'),
  ).toBe('25')
  await wrapper.get('.marketplace-filter-panel__heading button').trigger('click')
  await flushPromises()
  await wrapper.get('input[type="search"]').setValue('mortgage')
  await new Promise((resolve) => setTimeout(resolve, 300))
  await flushPromises()
  expect(
    urls
      .filter((url) => url.pathname === '/api/data-quality/overview')
      .slice(-1)[0]
      ?.searchParams.get('search'),
  ).toBe('mortgage')
  fail = true
  await wrapper.get('input[name="asset-type"][value="5"]').setValue(true)
  await flushPromises()
  expect(wrapper.get('[role="alert"]').text()).toContain(
    'Data assets for this domain could not be loaded',
  )
  expect(urls.some((url) => url.pathname === '/api/assets')).toBe(false)
  fail = false
  await wrapper.get('.assets-browse__retry').trigger('click')
  await flushPromises()
  expect(wrapper.find('[role="alert"]').exists()).toBe(false)
  expect(
    urls
      .filter((url) => url.pathname === '/api/data-quality/overview')
      .every((url) => url.searchParams.getAll('data_domain_ids').join() === '10,11,12'),
  ).toBe(true)
  await wrapper.setProps({ domainIds: [20] })
  await flushPromises()
  expect(
    urls
      .filter((url) => url.pathname === '/api/data-quality/overview')
      .slice(-1)[0]
      ?.searchParams.getAll('data_domain_ids'),
  ).toEqual(['20'])
  const count = urls.length
  await wrapper.setProps({ domainIds: [] })
  await flushPromises()
  expect(urls).toHaveLength(count)
  wrapper.unmount()
})

describe('DataAssetsOverview', () => {
  it('does not announce zero assets before the catalogue responds', async () => {
    // A pending request is an unknown count rather than an empty catalogue.
    vi.stubGlobal(
      'fetch',
      vi.fn(() => new Promise<Response>(() => {})),
    )
    const wrapper = mount(DataAssetsOverview)
    expect(wrapper.get('[aria-label="Data assets"]').attributes('aria-busy')).toBe('true')
    // The compact hero introduces Assets; search belongs to the shared filter panel.
    expect(wrapper.get('[data-page-frame]').attributes('data-breadcrumb-placement')).toBe(
      'integrated',
    )
    const hero = wrapper.get('.entity-hero--bleed[data-hero-family="asset"]')
    expect(hero.get('#data-assets-title').text()).toBe('Browse data assets')
    expect(hero.get('.marketplace-brand-statement').text().replace(/\s+/g, ' ')).toBe(
      'Discover trusted data',
    )
    expect(hero.find('input[type="search"]').exists()).toBe(false)
    const panel = wrapper.get('.marketplace-filter-panel')
    expect(panel.find('input#data-assets-search').exists()).toBe(true)
    expect(panel.get('label[for="data-assets-search"]').text()).toBe('Search data assets')
    expect(wrapper.find('.assets-browse__results input[type="search"]').exists()).toBe(false)
    expect(wrapper.find('.assets-browse__summary strong').exists()).toBe(false)
    expect(wrapper.text()).toContain('Loading data assets')
    wrapper.unmount()
  })
  it('uses backend quality data, filters and sorts server-side, and links to the Asset', async () => {
    localStorage.removeItem('marketplace.view.assets')
    const requestUrls: URL[] = []
    const asset = {
      id: 5,
      asset_type_id: 4,
      name: 'customer',
      display_name: 'Customer table',
      description: 'Customer records',
      status: 'active',
      origin: 'discovered',
      source_system_id: 3,
      external_id: 'table-5',
      external_qualified_name: 'warehouse.customer',
      external_url: null,
      metadata_json: null,
      created_at: '2026-10-01T00:00:00Z',
      updated_at: '2026-10-02T00:00:00Z',
      first_discovered_at: null,
      last_seen_at: null,
      metadata_updated_at: null,
    }
    const fetch = vi.fn((input: RequestInfo | URL) => {
      const url = new URL(String(input), 'http://localhost')
      requestUrls.push(url)
      if (url.pathname === '/api/assets/source-types')
        return Promise.resolve(
          new Response(
            JSON.stringify([
              { code: 'unity_catalog', name: 'Unity Catalog (REST)' },
              { code: 'mongodb', name: 'MongoDB' },
            ]),
            { headers: { 'Content-Type': 'application/json' } },
          ),
        )
      const response =
        url.pathname === '/api/asset-types'
          ? {
              items: [
                {
                  id: 4,
                  code: 'table',
                  name: 'Table',
                  description: null,
                  icon: null,
                  is_active: true,
                  is_system_default: true,
                  sort_order: 10,
                  created_at: '2026-10-01T00:00:00Z',
                  updated_at: '2026-10-01T00:00:00Z',
                  asset_count: 1,
                },
                { id: 5, code: 'view', name: 'View', asset_count: 0 },
                { id: 6, code: 'column', name: 'Column', asset_count: 12 },
              ],
              total: 3,
            }
          : url.pathname === '/api/classifications/effective/batch'
            ? []
            : url.pathname === '/api/data-quality/overview'
              ? {
                  items: url.searchParams.has('rag_status')
                    ? []
                    : [
                        {
                          asset: {
                            id: 5,
                            name: 'Customer table',
                            asset_type_id: 4,
                            asset_type_name: 'Table',
                            source_system_id: 3,
                            source_system_name: 'Warehouse',
                            data_domain_id: null,
                            data_domain_name: null,
                          },
                          asset_record: asset,
                          score: '96.00',
                          rag_status: 'green',
                          coverage: '100.00',
                          assessed_at: '2026-10-02T12:00:00',
                          total_checks: 2,
                          passed_checks: 2,
                          warned_checks: 0,
                          failed_checks: 0,
                          error_checks: 0,
                          last_execution_at: '2026-10-02T12:00:00',
                        },
                      ],
                  total: url.searchParams.has('rag_status') ? 0 : 1,
                  offset: 0,
                  limit: 25,
                  summary: {
                    total_assets: 1,
                    green_assets: 1,
                    amber_assets: 0,
                    red_assets: 0,
                    unknown_assets: 0,
                    average_score: '96.00',
                    average_coverage: '100.00',
                  },
                }
              : { items: [], total: 0 }
      return Promise.resolve(
        new Response(JSON.stringify(response), {
          headers: { 'Content-Type': 'application/json' },
        }),
      )
    })
    vi.stubGlobal('fetch', fetch)
    const wrapper = mount(DataAssetsOverview)
    await flushPromises()

    expect(wrapper.text()).toContain('Browse data assets')
    expect(wrapper.text()).toContain('Table')
    expect(wrapper.get('a[href="#assets/5"]').text()).toBe('Customer table')
    expect(wrapper.text()).toContain('warehouse.customer')
    expect(wrapper.get('.assets-browse__quality-badge').text()).toContain('96%')
    expect(wrapper.get('.assets-browse__quality-summary').text()).toContain('Healthy')
    // Counts describe the whole catalogue, so populated types stay available beyond the visible page.
    expect(wrapper.findAll('input[name="asset-type"] + span').map((node) => node.text())).toEqual([
      'Table',
      'Column',
    ])
    expect(wrapper.find('input[name="asset-type"][value="5"]').exists()).toBe(false)
    await wrapper.get('input[name="asset-type"][value="6"]').setValue(true)
    await flushPromises()
    expect(
      requestUrls
        .filter((url) => url.pathname === '/api/data-quality/overview')
        .slice(-1)[0]
        ?.searchParams.get('asset_type_id'),
    ).toBe('6')
    await wrapper.get('.marketplace-filter-panel__heading button').trigger('click')
    await flushPromises()
    expect(
      requestUrls
        .filter((url) => url.pathname === '/api/data-quality/overview')
        .slice(-1)[0]
        ?.searchParams.has('asset_type_id'),
    ).toBe(false)
    expect(
      wrapper.findAll('input[name="asset-source-type"] + span').map((node) => node.text()),
    ).toEqual(['All source system types', 'MongoDB', 'Unity Catalog (REST)'])
    await wrapper.get('input[name="asset-source-type"][value="unity_catalog"]').setValue(true)
    await flushPromises()
    expect(
      requestUrls
        .filter((url) => url.pathname === '/api/data-quality/overview')
        .slice(-1)[0]
        ?.searchParams.getAll('source_types'),
    ).toEqual(['unity_catalog'])
    await wrapper.get('input[name="asset-source-type"][value=""]').setValue(true)
    await flushPromises()

    expect(
      requestUrls
        .find((url) => url.pathname === '/api/data-quality/overview')
        ?.searchParams.get('search_check_names'),
    ).toBe('false')

    await wrapper.get('.assets-browse__sort-button').trigger('click')
    await flushPromises()
    const sortedRequests = requestUrls.filter(
      (url) => url.pathname === '/api/data-quality/overview',
    )
    const sortedRequest = sortedRequests[sortedRequests.length - 1]
    expect(sortedRequest?.searchParams.get('sort_by')).toBe('score')
    expect(sortedRequest?.searchParams.get('sort_direction')).toBe('desc')

    await wrapper.get('input[name="asset-quality"][value="red"]').setValue()
    await flushPromises()
    const filteredRequests = requestUrls.filter(
      (url) => url.pathname === '/api/data-quality/overview',
    )
    const filteredRequest = filteredRequests[filteredRequests.length - 1]
    expect(filteredRequest?.searchParams.get('rag_status')).toBe('red')
    expect(wrapper.text()).toContain('No data assets match your filters.')
    expect(wrapper.get('.assets-browse__quality-summary').text()).toContain('Healthy1')
    wrapper.unmount()
  })

  it('shows public quality scores and filters for anonymous catalogue visitors', async () => {
    localStorage.removeItem('marketplace.view.assets')
    setAnonymousVisitor(true)
    const requestPaths: string[] = []
    const asset = {
      id: 8,
      asset_type_id: 4,
      name: 'public_table',
      display_name: 'Public table',
      description: null,
      status: 'active',
      origin: 'manual',
      source_system_id: null,
      external_id: null,
      external_qualified_name: null,
      external_url: null,
      metadata_json: null,
      created_at: '2026-10-01T00:00:00Z',
      updated_at: '2026-10-02T00:00:00Z',
      first_discovered_at: null,
      last_seen_at: null,
      metadata_updated_at: null,
    }
    vi.stubGlobal(
      'fetch',
      vi.fn((input: RequestInfo | URL) => {
        const url = new URL(String(input), 'http://localhost')
        requestPaths.push(url.pathname)
        const body =
          url.pathname === '/api/public/asset-types'
            ? { items: [], total: 0 }
            : url.pathname === '/api/public/data-quality/overview'
              ? {
                  items: [
                    {
                      asset: { id: asset.id, name: asset.display_name },
                      asset_record: asset,
                      score: '90.00',
                      rag_status: 'amber',
                      assessed_at: '2026-10-02T12:00:00',
                    },
                  ],
                  total: 1,
                  summary: {
                    total_assets: 1,
                    monitored_assets: 1,
                    green_assets: 0,
                    amber_assets: 1,
                    red_assets: 0,
                    unknown_assets: 0,
                  },
                }
              : []
        return Promise.resolve(
          new Response(JSON.stringify(body), {
            headers: { 'Content-Type': 'application/json' },
          }),
        )
      }),
    )
    const wrapper = mount(DataAssetsOverview)
    await flushPromises()

    expect(requestPaths).toContain('/api/public/data-quality/overview')
    expect(requestPaths).not.toContain('/api/data-quality/overview')
    expect(wrapper.text()).not.toContain('Sign in to view Data Quality information.')
    expect(wrapper.get('.assets-browse__quality-badge').text()).toBe('90%')
    expect(wrapper.find('input[name="asset-quality"][value="red"]').exists()).toBe(true)
    wrapper.unmount()
  })

  it('offers retry when the quality overview fails for a signed-in visitor', async () => {
    localStorage.removeItem('marketplace.view.assets')
    let qualityAttempts = 0
    const asset = {
      id: 9,
      asset_type_id: 4,
      name: 'retry_table',
      display_name: 'Retry table',
      description: null,
      status: 'active',
      origin: 'manual',
      source_system_id: null,
      external_id: null,
      external_qualified_name: null,
      external_url: null,
      metadata_json: null,
      created_at: '2026-10-01T00:00:00Z',
      updated_at: '2026-10-02T00:00:00Z',
      first_discovered_at: null,
      last_seen_at: null,
      metadata_updated_at: null,
    }
    vi.stubGlobal(
      'fetch',
      vi.fn((input: RequestInfo | URL) => {
        const url = new URL(String(input), 'http://localhost')
        if (url.pathname === '/api/data-quality/overview') {
          qualityAttempts++
          if (qualityAttempts === 1) {
            return Promise.resolve(
              new Response(JSON.stringify({ detail: 'Temporary failure' }), {
                status: 503,
                headers: { 'Content-Type': 'application/json' },
              }),
            )
          }
          return Promise.resolve(
            new Response(
              JSON.stringify({
                items: [
                  {
                    asset: {
                      id: 9,
                      name: 'Retry table',
                      asset_type_id: 4,
                      asset_type_name: 'Table',
                      source_system_id: null,
                      source_system_name: null,
                      data_domain_id: null,
                      data_domain_name: null,
                    },
                    asset_record: asset,
                    score: '90.00',
                    rag_status: 'amber',
                    coverage: '100.00',
                    assessed_at: '2026-10-02T12:00:00',
                    total_checks: 1,
                    passed_checks: 1,
                    warned_checks: 0,
                    failed_checks: 0,
                    error_checks: 0,
                    last_execution_at: '2026-10-02T12:00:00',
                  },
                ],
                total: 1,
                offset: 0,
                limit: 25,
                summary: {
                  total_assets: 1,
                  green_assets: 0,
                  amber_assets: 1,
                  red_assets: 0,
                  unknown_assets: 0,
                  average_score: '90.00',
                  average_coverage: '100.00',
                },
              }),
              { headers: { 'Content-Type': 'application/json' } },
            ),
          )
        }
        const body =
          url.pathname === '/api/asset-types'
            ? { items: [], total: 0 }
            : url.pathname === '/api/assets'
              ? { items: [asset], total: 1 }
              : []
        return Promise.resolve(
          new Response(JSON.stringify(body), {
            headers: { 'Content-Type': 'application/json' },
          }),
        )
      }),
    )
    const wrapper = mount(DataAssetsOverview)
    await flushPromises()

    expect(wrapper.text()).toContain('Data Quality could not be loaded.')
    await wrapper.get('button.assets-browse__retry').trigger('click')
    await flushPromises()

    expect(qualityAttempts).toBe(2)
    expect(wrapper.get('.assets-browse__quality-badge').text()).toContain('90%')
    expect(wrapper.text()).not.toContain('Data Quality could not be loaded.')
    wrapper.unmount()
  })
})

it('clears filters while preserving bookmarked search, pending edits and sorting', async () => {
  // Filter recovery retains the visible query, including an edit whose debounce is still pending.
  vi.useFakeTimers()
  window.history.replaceState(
    null,
    '',
    '#assets?q=Policy&status=active&sort=quality-desc&offset=25',
  )
  const urls: URL[] = []
  vi.stubGlobal(
    'fetch',
    vi.fn((input: RequestInfo | URL) => {
      const url = new URL(String(input), 'http://localhost')
      urls.push(url)
      const body = url.pathname.endsWith('/source-types')
        ? []
        : {
            items: [],
            total: 50,
            summary: { green_assets: 0, amber_assets: 0, red_assets: 0, unknown_assets: 50 },
          }
      return Promise.resolve(
        new Response(JSON.stringify(body), { headers: { 'Content-Type': 'application/json' } }),
      )
    }),
  )
  const wrapper = mount(DataAssetsOverview)
  await flushPromises()
  const input = wrapper.get('#data-assets-search')
  expect((input.element as HTMLInputElement).value).toBe('Policy')
  await input.setValue('Pending search')
  await wrapper.get('.marketplace-filter-panel__heading button').trigger('click')
  await vi.advanceTimersByTimeAsync(300)
  await flushPromises()
  const cleared = urls.filter((url) => url.pathname.endsWith('/data-quality/overview')).slice(-1)[0]
  expect(cleared?.searchParams.get('search')).toBe('Pending search')
  expect(cleared?.searchParams.getAll('statuses')).toEqual([])
  expect(cleared?.searchParams.get('offset')).toBe('0')
  expect(cleared?.searchParams.get('sort_by')).toBe('score')
  expect(cleared?.searchParams.get('sort_direction')).toBe('desc')
  expect((input.element as HTMLInputElement).value).toBe('Pending search')
  expect(new URLSearchParams(window.location.hash.split('?')[1]).get('q')).toBe('Pending search')
  expect(window.location.hash).not.toContain('status=')
  wrapper.unmount()
  window.history.replaceState(null, '', '#assets')
})

it('keeps the source type filter on the asset-list fallback and clears it with other filters', async () => {
  // A quality outage must not show Assets belonging to a different source technology.
  const urls: URL[] = []
  vi.stubGlobal(
    'fetch',
    vi.fn((input: RequestInfo | URL) => {
      const url = new URL(String(input), 'http://localhost')
      urls.push(url)
      const unavailable = url.pathname === '/api/data-quality/overview'
      const body =
        url.pathname === '/api/assets/source-types'
          ? [{ code: 'mongodb', name: 'MongoDB' }]
          : { items: [], total: 0 }
      return Promise.resolve(
        new Response(JSON.stringify(body), {
          status: unavailable ? 503 : 200,
          headers: { 'Content-Type': 'application/json' },
        }),
      )
    }),
  )
  const wrapper = mount(DataAssetsOverview)
  await flushPromises()
  await wrapper.get('input[name="asset-source-type"][value="mongodb"]').setValue(true)
  await flushPromises()
  expect(
    urls
      .filter((url) => url.pathname === '/api/assets')
      .slice(-1)[0]
      ?.searchParams.getAll('source_types'),
  ).toEqual(['mongodb'])
  await wrapper.get('.marketplace-filter-panel__heading button').trigger('click')
  await flushPromises()
  expect(
    urls
      .filter((url) => url.pathname === '/api/assets')
      .slice(-1)[0]
      ?.searchParams.has('source_types'),
  ).toBe(false)
  wrapper.unmount()
})
