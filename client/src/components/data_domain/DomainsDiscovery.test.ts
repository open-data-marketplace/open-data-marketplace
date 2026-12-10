import { chooseSelectOption, dataProductPageFixture } from '../../testUtils'
import { flushPromises, mount } from '@vue/test-utils'
import { afterEach, describe, expect, it, vi } from 'vitest'
import DomainsDiscovery from './DomainsDiscovery.vue'
import DomainIconBadge from './DomainIconBadge.vue'
import AppSelect from '../shared/AppSelect.vue'

const domains = [
  {
    id: 7,
    name: 'Risk',
    description: 'Monitoring and assessments',
    functional_owner_id: 1,
    icon: 'shield',
  },
  {
    id: 9,
    name: 'Finance',
    description: 'Planning and reporting',
    functional_owner_id: 1,
    icon: null,
  },
]
const glossaries = [
  { id: 11, domain_id: 7 },
  { id: 12, domain_id: 7 },
]
const qualityItems = [
  {
    domain_id: 7,
    domain_name: 'Risk',
    description: 'Monitoring and assessments',
    icon: 'shield',
    score: '96.00',
    rag_status: 'green',
    coverage: '100.00',
    asset_coverage: '100.00',
    total_assets: 3,
    assessed_assets: 3,
    unassessed_assets: 0,
    unknown_assessments: 0,
    total_active_checks: 4,
    passed_checks: 4,
    warned_checks: 0,
    failed_checks: 0,
    error_checks: 0,
    missing_checks: 0,
    assessed_at: '2026-10-27T12:00:00',
  },
  {
    domain_id: 9,
    domain_name: 'Finance',
    description: 'Planning and reporting',
    icon: null,
    score: null,
    rag_status: 'unknown',
    coverage: '0.00',
    asset_coverage: '0.00',
    total_assets: 0,
    assessed_assets: 0,
    unassessed_assets: 0,
    unknown_assessments: 0,
    total_active_checks: 0,
    passed_checks: 0,
    warned_checks: 0,
    failed_checks: 0,
    error_checks: 0,
    missing_checks: 0,
    assessed_at: null,
  },
]
function response(body: unknown, status = 200) {
  return new Response(JSON.stringify(body), { status })
}
function qualityPage(url: string) {
  const params = new URL(url, 'http://localhost').searchParams
  const search = params.get('search')?.toLocaleLowerCase() ?? ''
  const scope = qualityItems.filter((item) =>
    `${item.domain_name} ${item.description}`.toLocaleLowerCase().includes(search),
  )
  let items = scope.filter(
    (item) => !params.has('rag_status') || item.rag_status === params.get('rag_status'),
  )
  const sortBy = params.get('sort_by')
  const descending = params.get('sort_direction') === 'desc'
  if (sortBy === 'score') {
    items = [...items].sort((first, second) => {
      if (first.score === null) return second.score === null ? 0 : 1
      if (second.score === null) return -1
      return (Number(first.score) - Number(second.score)) * (descending ? -1 : 1)
    })
  } else {
    items = [...items].sort(
      (first, second) =>
        first.domain_name.localeCompare(second.domain_name) * (descending ? -1 : 1),
    )
  }
  return {
    items,
    total: items.length,
    offset: 0,
    limit: 1000,
    summary: {
      total_domains: scope.length,
      green_domains: scope.filter((item) => item.rag_status === 'green').length,
      amber_domains: scope.filter((item) => item.rag_status === 'amber').length,
      red_domains: scope.filter((item) => item.rag_status === 'red').length,
      unknown_domains: scope.filter((item) => item.rag_status === 'unknown').length,
    },
  }
}
function mockData() {
  vi.stubGlobal(
    'fetch',
    vi.fn().mockImplementation((url: string) => {
      if (url.startsWith('/api/data-quality/domains/overview'))
        return Promise.resolve(response(qualityPage(url)))
      return Promise.resolve(
        response(
          url.startsWith('/api/domains')
            ? domains
            : url.startsWith('/api/glossaries')
              ? url.includes('/terms')
                ? { items: [], total: url.includes('/11/') ? 120 : 3 }
                : glossaries
              : url.startsWith('/api/use-cases')
                ? {
                    items: [
                      { id: 1, domain_id: 7 },
                      { id: 2, domain_id: 7 },
                      { id: 3, domain_id: 9 },
                    ],
                    total: 3,
                  }
                : dataProductPageFixture([
                    { id: 1, domain_id: 7 },
                    { id: 2, domain_id: 7 },
                  ]),
        ),
      )
    }),
  )
}
afterEach(() => vi.unstubAllGlobals())

describe('DomainsDiscovery', () => {
  it.each([false, true])(
    'shows only root domains, including when quality fails: %s',
    async (qualityFails) => {
      // Both API paths must use the same scope so a quality outage cannot reveal subdomains.
      mockData()
      const originalFetch = fetch
      const child = { ...domains[0], id: 21, name: 'Belgium', parent_domain_id: 7 }
      const fetchMock = vi.fn((url: string) => {
        const params = new URL(url, 'http://localhost').searchParams
        const rootOnly = params.get('root_only') === 'true'
        if (url.startsWith('/api/domains'))
          return Promise.resolve(response(rootOnly ? domains : [...domains, child]))
        if (url.startsWith('/api/data-quality/domains/overview')) {
          if (qualityFails) return Promise.resolve(response({ detail: 'Unavailable' }, 503))
          const page = qualityPage(url)
          if (!rootOnly) {
            page.items.push({ ...qualityItems[1], domain_id: child.id, domain_name: child.name })
            page.total++
            page.summary.total_domains++
            page.summary.unknown_domains++
          }
          return Promise.resolve(response(page))
        }
        return originalFetch(url)
      })
      vi.stubGlobal('fetch', fetchMock)
      const wrapper = mount(DomainsDiscovery)
      await flushPromises()
      expect(wrapper.findAll('.domain-discovery-card h2').map((item) => item.text())).toEqual([
        'Finance',
        'Risk',
      ])
      expect(wrapper.text()).toContain('2 domains')
      expect(wrapper.text()).not.toContain('Belgium')
      if (!qualityFails)
        expect(wrapper.get('.domain-quality-summary__badges').text()).toContain('1 Not assessed')
      const scopedRequests = fetchMock.mock.calls
        .map(([url]) => url)
        .filter(
          (url) =>
            url.startsWith('/api/domains') || url.startsWith('/api/data-quality/domains/overview'),
        )
      expect(scopedRequests).toHaveLength(2)
      expect(
        scopedRequests.every(
          (url) => new URL(url, 'http://localhost').searchParams.get('root_only') === 'true',
        ),
      ).toBe(true)
      wrapper.unmount()
    },
  )

  it('keeps the sort menu inside its filter dialog for accessible mobile selection', async () => {
    const dialog = document.createElement('dialog')
    document.body.append(dialog)
    const wrapper = mount(AppSelect, {
      attachTo: dialog,
      props: {
        id: 'modal-sort',
        label: 'Sort by',
        modelValue: 'name-asc',
        options: [
          { value: 'name-asc', label: 'Name (A-Z)' },
          { value: 'name-desc', label: 'Name (Z-A)' },
        ],
      },
    })
    try {
      await wrapper.get('button').trigger('click')
      expect(dialog.querySelector('[role="listbox"]')).not.toBeNull()
      const option = dialog.querySelector('[role="option"][aria-selected="false"]') as HTMLElement
      option.click()
      await wrapper.vm.$nextTick()
      expect(wrapper.emitted('update:modelValue')).toEqual([['name-desc']])
    } finally {
      wrapper.unmount()
      dialog.remove()
    }
  })
  it('renders real domains, persisted icons and related product counts without administration controls', async () => {
    mockData()
    const wrapper = mount(DomainsDiscovery)
    expect(wrapper.text()).toContain('Loading domains...')
    await flushPromises()
    expect(wrapper.get('h1').text()).toBe('Data domains')
    // Discovery shares one compact hero search and full-width results with the other browse pages.
    expect(wrapper.find('.page-header--browse .marketplace-filter-bar').exists()).toBe(true)
    expect(wrapper.findAll('input[type="search"]')).toHaveLength(1)
    expect(wrapper.find('.domain-filter-panel').exists()).toBe(false)
    expect(wrapper.get('.marketplace-brand-statement').text()).toBe(
      'Explore data by business domain.',
    )
    expect(wrapper.findAll('.domain-discovery-card h2').map((title) => title.text())).toEqual([
      'Finance',
      'Risk',
    ])
    expect(
      wrapper
        .findAll('.domain-discovery-card')
        .map((card) => card.findAll('.domain-metric').map((metric) => metric.text())),
    ).toEqual([
      ['0Data products', '1Use cases', '0Business terms'],
      ['2Data products', '2Use cases', '123Business terms'],
    ])
    expect(wrapper.findAllComponents(DomainIconBadge).map((badge) => badge.props('icon'))).toEqual([
      null,
      'shield',
    ])
    expect(wrapper.text()).not.toMatch(
      /Create domain|Create new domain|Edit|Delete|Active|Functional/,
    )
    await wrapper.get('a[aria-label="Explore Risk"]').trigger('click')
    expect(wrapper.emitted('navigate')).toEqual([['domains/7']])
  })

  it('synchronizes search, sorts domains and resets filters', async () => {
    mockData()
    const wrapper = mount(DomainsDiscovery)
    await flushPromises()
    await wrapper.get('#domains-discovery-search').setValue('ASSESSMENTS')
    expect(wrapper.findAll('.domain-discovery-card')).toHaveLength(1)
    await wrapper.get('#domains-discovery-search').setValue('missing')
    expect(wrapper.text()).toContain('No data domains match your filters')
    await wrapper.get('.discovery-empty button').trigger('click')
    await chooseSelectOption(wrapper, 'domains-discovery-sort', 'Name (Z-A)')
    await flushPromises()
    expect(wrapper.findAll('.domain-discovery-card h2').map((title) => title.text())).toEqual([
      'Risk',
      'Finance',
    ])
    await chooseSelectOption(wrapper, 'domains-discovery-sort', 'Name (A-Z)')
    await flushPromises()
    expect(wrapper.findAll('.domain-discovery-card h2').map((title) => title.text())).toEqual([
      'Finance',
      'Risk',
    ])
  })

  it('omits unavailable counts instead of inventing zeros', async () => {
    vi.stubGlobal(
      'fetch',
      vi.fn().mockImplementation((url: string) =>
        Promise.resolve(
          url.startsWith('/api/data-quality/domains/overview')
            ? response(qualityPage(url))
            : url.startsWith('/api/domains')
              ? response(domains)
              : url.startsWith('/api/glossaries')
                ? response({ detail: 'Unavailable' }, 500)
                : url.startsWith('/api/use-cases')
                  ? response({ detail: 'Unavailable' }, 500)
                  : response(
                      dataProductPageFixture([
                        { id: 1, domain_id: 7 },
                        { id: 2, domain_id: 7 },
                      ]),
                    ),
        ),
      ),
    )
    const wrapper = mount(DomainsDiscovery)
    await flushPromises()
    expect(wrapper.findAll('.domain-discovery-card')).toHaveLength(2)
    expect(wrapper.findAll('.domain-metric')).toHaveLength(2)
    expect(wrapper.text()).not.toContain('Use cases')
    expect(wrapper.text()).toContain('Use case counts are unavailable.')
    expect(wrapper.text()).toContain('Business term counts are unavailable.')
  })

  it('retries failed term totals without showing partial counts or hiding other metrics', async () => {
    let fail = true
    vi.stubGlobal(
      'fetch',
      vi.fn().mockImplementation((url: string) => {
        if (url.startsWith('/api/data-quality/domains/overview'))
          return Promise.resolve(response(qualityPage(url)))
        if (url.startsWith('/api/domains')) return Promise.resolve(response(domains))
        if (url.startsWith('/api/glossaries')) {
          if (!url.includes('/terms')) return Promise.resolve(response(glossaries))
          if (fail && url.includes('/12/'))
            return Promise.resolve(response({ detail: 'Unavailable' }, 500))
          return Promise.resolve(response({ items: [], total: 2 }))
        }
        if (url.startsWith('/api/use-cases'))
          return Promise.resolve(response({ items: [], total: 0 }))
        return Promise.resolve(
          response(
            url.startsWith('/api/data-products/discovery') ? dataProductPageFixture([]) : [],
          ),
        )
      }),
    )
    const wrapper = mount(DomainsDiscovery)
    await flushPromises()
    expect(wrapper.findAll('.domain-metric')).toHaveLength(4)
    expect(wrapper.findAll('.domain-metric').map((metric) => metric.text())).toEqual([
      '0Data products',
      '0Use cases',
      '0Data products',
      '0Use cases',
    ])
    const message = wrapper
      .findAll('[role="status"]')
      .find((status) => status.text().includes('Business term counts are unavailable.'))
    expect(message).toBeDefined()
    fail = false
    await message!.get('button').trigger('click')
    await flushPromises()
    expect(
      wrapper
        .findAll('.domain-discovery-card')
        .map((card) => card.findAll('.domain-metric')[2].text()),
    ).toEqual(['0Business terms', '4Business terms'])
    expect(wrapper.text()).not.toContain('Business term counts are unavailable.')
  })

  it('loads use case counts from every API page', async () => {
    const useCases = Array.from({ length: 101 }, (_, id) => ({ id, domain_id: 7 }))
    useCases.push({ id: 101, domain_id: 9 })
    vi.stubGlobal(
      'fetch',
      vi.fn().mockImplementation((url: string) => {
        if (url.startsWith('/api/data-quality/domains/overview'))
          return Promise.resolve(response(qualityPage(url)))
        if (url.startsWith('/api/domains')) return Promise.resolve(response(domains))
        if (url.startsWith('/api/use-cases')) {
          const offset = Number(new URL(url, 'http://localhost').searchParams.get('offset'))
          const page = useCases.slice(offset, offset + 100)
          return Promise.resolve(response({ items: page, total: useCases.length }))
        }
        return Promise.resolve(
          response(
            url.startsWith('/api/data-products/discovery') ? dataProductPageFixture([]) : [],
          ),
        )
      }),
    )
    const wrapper = mount(DomainsDiscovery)
    await flushPromises()
    expect(
      wrapper
        .findAll('.domain-discovery-card')
        .map((card) => card.findAll('.domain-metric')[1].text()),
    ).toEqual(['1Use cases', '101Use cases'])
  })

  it('filters and sorts Data Domains with backend quality values', async () => {
    mockData()
    const wrapper = mount(DomainsDiscovery)
    await flushPromises()
    expect(wrapper.text()).toContain('96%')
    expect(wrapper.text()).toContain('Not assessed')
    await chooseSelectOption(wrapper, 'domains-discovery-quality', 'Not assessed (1)')
    await flushPromises()
    expect(wrapper.findAll('.domain-discovery-card h2').map((title) => title.text())).toEqual([
      'Finance',
    ])
    expect(wrapper.text()).toContain('1 Not assessed')
    const calls = vi.mocked(fetch).mock.calls.map(([url]) => String(url))
    expect(calls.some((url) => url.includes('rag_status=unknown'))).toBe(true)
  })

  it('shows an accessible quality bar, score, pill and assessment count in order', async () => {
    mockData()
    const wrapper = mount(DomainsDiscovery)
    await flushPromises()
    const row = wrapper.get('a[aria-label="Explore Risk"] .domain-quality-row')
    expect(row.get('progress').attributes()).toMatchObject({
      value: '96',
      max: '100',
      'aria-label': '96% quality score for Risk',
    })
    expect(row.element.children[2].textContent?.trim()).toBe('96%')
    expect(row.element.children[3].textContent?.trim()).toBe('Healthy')
    expect(row.element.children[4].textContent?.trim()).toBe('3/3 assets assessed')
    expect(row.find('.marketplace-status-badge__indicator').exists()).toBe(false)
    expect(
      wrapper.findAll('.domain-quality-summary__badges .marketplace-status-badge__indicator'),
    ).toHaveLength(4)
  })

  it('shows a neutral bar without a percentage for unassessed domains, even with a recorded zero', async () => {
    mockData()
    const originalFetch = fetch
    vi.stubGlobal('fetch', (url: string) =>
      url.startsWith('/api/data-quality/domains/overview')
        ? Promise.resolve(
            response({
              ...qualityPage(url),
              items: [{ ...qualityItems[1], score: '0.00', total_assets: 8, unassessed_assets: 8 }],
              total: 1,
            }),
          )
        : originalFetch(url),
    )
    const wrapper = mount(DomainsDiscovery)
    await flushPromises()
    const row = wrapper.get('.domain-quality-row')
    expect(row.classes()).toContain('domain-quality-row--unscored')
    expect(row.find('.domain-quality-row__track').exists()).toBe(true)
    expect(row.find('progress').exists()).toBe(false)
    expect(row.find('.domain-quality-row__score').exists()).toBe(false)
    expect(row.get('.domain-quality-row__status').text()).toBe('Not assessed')
    expect(row.get('.domain-quality-row__coverage').text()).toBe('0/8 assets assessed')
  })

  it('keeps domain discovery available and retries when the quality overview fails', async () => {
    let fail = true
    vi.stubGlobal(
      'fetch',
      vi.fn().mockImplementation((url: string) => {
        if (url.startsWith('/api/data-quality/domains/overview'))
          return Promise.resolve(
            fail
              ? response({ detail: 'Quality service unavailable' }, 503)
              : response(qualityPage(url)),
          )
        return Promise.resolve(
          response(
            url.startsWith('/api/domains')
              ? domains
              : url.startsWith('/api/use-cases')
                ? { items: [], total: 0 }
                : url.startsWith('/api/glossaries')
                  ? url.includes('/terms')
                    ? { items: [], total: 0 }
                    : glossaries
                  : dataProductPageFixture([]),
          ),
        )
      }),
    )
    const wrapper = mount(DomainsDiscovery)
    await flushPromises()
    expect(wrapper.findAll('.domain-discovery-card')).toHaveLength(2)
    expect(wrapper.text()).toContain('Data Quality information is unavailable')
    fail = false
    await wrapper.get('.domain-quality-message button').trigger('click')
    await flushPromises()
    expect(wrapper.text()).toContain('96%')
    expect(wrapper.text()).not.toContain('Data Quality information is unavailable')
  })

  it('handles empty data and retries domain load failures', async () => {
    let fail = true
    vi.stubGlobal(
      'fetch',
      vi.fn().mockImplementation((url: string) =>
        Promise.resolve(
          url.startsWith('/api/data-quality/domains/overview')
            ? response({
                items: [],
                total: 0,
                offset: 0,
                limit: 1000,
                summary: {
                  total_domains: 0,
                  green_domains: 0,
                  amber_domains: 0,
                  red_domains: 0,
                  unknown_domains: 0,
                },
              })
            : fail && url.startsWith('/api/domains')
              ? response({ detail: 'Domains unavailable' }, 500)
              : response([]),
        ),
      ),
    )
    const wrapper = mount(DomainsDiscovery)
    await flushPromises()
    expect(wrapper.get('[role="alert"]').text()).toBe('Domains unavailable')
    fail = false
    await wrapper.get('.discovery-empty button').trigger('click')
    await flushPromises()
    expect(wrapper.text()).toContain('No data domains yet')
  })
})
