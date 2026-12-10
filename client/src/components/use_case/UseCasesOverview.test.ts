import { flushPromises, mount, type VueWrapper } from '@vue/test-utils'
import { afterEach, describe, expect, it, vi } from 'vitest'
import { chooseSelectOption } from '../../testUtils'
import UseCasesOverview from './UseCasesOverview.vue'
import { getEffectiveCapabilities } from '../../services/authorization'

const adminUser = {
  id: 1,
  username: 'admin',
  firstname: 'Admin',
  lastname: 'User',
  email: 'admin@example.com',
  is_disabled: false,
  roles_and_responsibilities: [],
  role: 'admin' as const,
}

function jsonResponse(status: number, body: unknown): Response {
  return new Response(JSON.stringify(body), {
    status,
    headers: { 'Content-Type': 'application/json' },
  })
}

function makeUseCases(count: number) {
  return Array.from({ length: count }, (_, index) => ({
    id: index + 1,
    name: `Use Case ${String(index + 1).padStart(2, '0')}`,
    description: `Insight for business segment ${index + 1}.`,
    strategic_importance: index === 0 ? ('critical' as const) : null,
    strategic_drivers: [] as string[],
    domain_name: 'Customer',
    owner_name: 'Admin User',
    business_value_summary: {
      type: index === 0 ? 'quantitative' : index === 1 ? 'qualitative' : 'unregistered',
      name: index === 1 ? 'Better customer experience' : 'Savings',
      amount: index === 0 ? '800000.00' : null,
      unit: 'EUR',
      frequency: 'RECURRING',
      recurrence_period: 'YEARLY',
      additional_benefits: 0,
    },
    linked_data_product_count: 3,
    data_quality_exposure: {
      status: 'healthy',
      label: 'DQ healthy',
      total_data_products: 3,
      red_products: 0,
      amber_products: 0,
      green_products: 3,
      unmonitored_products: 0,
      monitoring_gap_products: 0,
    },
    business_objective: 'Improve retention.',
    type: index % 2 ? ('defensive' as const) : ('offensive' as const),
    use_case_owner_id: 1,
    domain_id: 10,
    status: 'active' as const,
    created_at: '2026-01-01T00:00:00',
    updated_at: '2026-09-15T00:00:00',
  }))
}

function mockUseCaseApi(records: ReturnType<typeof makeUseCases>) {
  const requests: URL[] = []
  const fetchMock = vi.fn(async (input: RequestInfo | URL) => {
    const url = new URL(String(input), 'http://localhost')
    requests.push(url)
    if (url.pathname.endsWith('/strategic-drivers'))
      return jsonResponse(200, [{ id: 1, code: 'risk_management', name: 'Risk Management' }])
    if (url.pathname === '/api/domains') {
      return jsonResponse(200, [
        { id: 10, name: 'Customer', description: '', functional_owner_id: 1 },
        { id: 20, name: 'Finance', description: '', functional_owner_id: 1 },
      ])
    }
    const search = url.searchParams.get('search')?.toLocaleLowerCase() ?? ''
    const sort = url.searchParams.get('sort')
    const offset = Number(url.searchParams.get('offset'))
    const limit = Number(url.searchParams.get('limit'))
    const domainIds = url.searchParams.getAll('domain_ids')
    const statuses = url.searchParams.getAll('statuses')
    const types = url.searchParams.getAll('types')
    const matches = records.filter(
      (record) =>
        `${record.name} ${record.description}`.toLocaleLowerCase().includes(search) &&
        (!domainIds.length || domainIds.includes(String(record.domain_id))) &&
        (!statuses.length || statuses.includes(record.status)) &&
        (!types.length || types.includes(record.type)),
    )
    if (sort === 'name-asc') matches.sort((first, second) => first.name.localeCompare(second.name))
    if (sort === 'name-desc') matches.sort((first, second) => second.name.localeCompare(first.name))
    return jsonResponse(200, {
      items: matches.slice(offset, offset + limit),
      total: matches.length,
      offset,
      limit,
      summary: {
        total_use_cases: matches.length,
        critical_use_cases: matches.filter((row) => row.strategic_importance === 'critical').length,
        critical_with_dq_risks: 0,
        expected_annual_value: {
          amount: '800000.00',
          currency: 'EUR',
          complete: false,
          eligible_benefits: 1,
          excluded_benefits: 0,
          use_cases_without_eligible_value: 1,
          reason: 'Partial data',
        },
      },
    })
  })
  vi.stubGlobal('fetch', fetchMock)
  return { fetchMock, requests }
}

const wrappers: VueWrapper[] = []
function mountOverview(user = adminUser) {
  const wrapper = mount(UseCasesOverview, { props: { currentUser: user } })
  wrappers.push(wrapper)
  return wrapper
}

async function applyFilter(wrapper: VueWrapper, key: string, values: string[]) {
  await wrapper.get(`#use-cases-${key}-trigger`).trigger('click')
  await flushPromises()
  const panel = document.getElementById(`use-cases-${key}-panel`)!
  for (const value of values) {
    panel.querySelector<HTMLInputElement>(`input[value="${value}"]`)!.click()
    await flushPromises()
  }
  panel.querySelector<HTMLButtonElement>('.filter-dropdown__footer .button')!.click()
  await flushPromises()
}

afterEach(() => {
  wrappers.splice(0).forEach((wrapper) => wrapper.unmount())
  vi.unstubAllGlobals()
})

describe('UseCasesOverview', () => {
  it('keeps contract product counts separate from direct-link quality evidence', async () => {
    const records = makeUseCases(2)
    records[0].data_quality_exposure.total_data_products = 0
    records[0].data_quality_exposure.green_products = 0
    records[0].data_quality_exposure.status = 'no_data_products'
    records[0].data_quality_exposure.label = 'No Data Products'
    records[1].linked_data_product_count = 0
    mockUseCaseApi(records)
    const wrapper = mountOverview()
    await flushPromises()
    const cards = wrapper.findAll('.use-case-card')
    expect(cards[0].get('.product-count').text()).toContain('3 Data Products')
    // Linked Data Products keep their package identity in the Use Case portfolio.
    expect(cards[0].find('.product-count .lucide-package').exists()).toBe(true)
    expect(cards[0].get('.exposure__details').text()).toContain(
      'No visible direct Data Product links are registered.',
    )
    expect(cards[1].get('.product-count').text()).toContain('0 Data Products')
    expect(cards[1].get('.exposure__details').text()).not.toContain(
      'No visible direct Data Product links are registered.',
    )
  })

  it('searches, sorts, paginates, and opens a real Use Case detail route', async () => {
    const { requests } = mockUseCaseApi(makeUseCases(14))
    const wrapper = mountOverview()
    await flushPromises()

    expect(wrapper.get('h1').text()).toBe('Real value with data')
    expect(wrapper.get('.marketplace-brand-statement').text()).toBe('From data to business impact.')
    const header = wrapper.getComponent({ name: 'MarketplacePageHeader' })
    expect(header.props()).toMatchObject({
      heroFamily: 'use-case',
      embedded: true,
      variant: 'banner',
      actionScope: 'page',
    })
    expect(header.find('.domains-hero__actions .marketplace-brand-statement').exists()).toBe(true)
    const leadingIcon = header.get('.marketplace-page-header__leading .entity-hero-icon')
    expect(leadingIcon.attributes('data-entity-type')).toBe('use_case')
    expect(leadingIcon.classes()).toContain('entity-icon--xl')
    expect(leadingIcon.classes()).toContain('entity-icon--soft')
    expect(header.find('.marketplace-page-header__leading .entity-icon-badge').exists()).toBe(false)
    expect(
      wrapper.find('.use-cases-hero > .container.page-header--hero.page-header--browse').exists(),
    ).toBe(true)
    expect(header.find('button.create-button').exists()).toBe(true)
    await wrapper.get('button.create-button').trigger('click')
    expect(wrapper.emitted('navigate')).toEqual([['use-cases/create']])
    expect(wrapper.get('input#use-cases-search').attributes('placeholder')).toBe(
      'Search use cases, domains, owners or keywords...',
    )
    expect(wrapper.get('#use-case-sort').attributes('aria-label')).toBe('Sort use cases')
    expect(wrapper.findAll('.use-case-card')).toHaveLength(6)
    expect(requests[0]?.searchParams.get('sort')).toBe('name-asc')
    expect(wrapper.get('.marketplace-filter-bar__clear-all').attributes('disabled')).toBeDefined()
    const firstBadges = wrapper.get('.use-case-card__badges').text()
    expect(firstBadges).toContain('Offensive')
    expect(firstBadges).toContain('Active')
    expect(wrapper.get('#use-case-results-title').text()).toBe('14 use cases')
    expect(wrapper.text()).toContain('Showing 1–6 of 14 use cases')

    await wrapper.get('.use-case-card__main').trigger('click')
    expect(wrapper.emitted('navigate')).toEqual([['use-cases/create'], ['use-cases/1']])

    await wrapper.get('.metadata-pagination nav button:last-of-type').trigger('click')
    await flushPromises()
    expect(requests[requests.length - 1]?.searchParams.get('offset')).toBe('6')
    expect(wrapper.text()).toContain('Showing 7–12 of 14 use cases')
    expect(wrapper.findAll('.use-case-card')).toHaveLength(6)

    await chooseSelectOption(wrapper, 'use-case-sort', 'Name (A-Z)')
    await flushPromises()
    expect(requests[requests.length - 1]?.searchParams.get('sort')).toBe('name-asc')
    expect(requests[requests.length - 1]?.searchParams.get('offset')).toBe('0')

    await wrapper.get('input#use-cases-search').setValue('Use Case 14')
    await new Promise((resolve) => setTimeout(resolve, 300))
    await flushPromises()
    expect(requests[requests.length - 1]?.searchParams.get('search')).toBe('Use Case 14')
    expect(requests[requests.length - 1]?.searchParams.get('offset')).toBe('0')
    expect(wrapper.findAll('.use-case-card')).toHaveLength(1)
    expect(wrapper.get('#use-case-results-title').text()).toBe('1 use case')
  })

  it('offers creation from an empty catalogue when the viewer can create use cases', async () => {
    mockUseCaseApi([])
    const wrapper = mountOverview()
    await flushPromises()

    const state = wrapper.get('.use-cases-state')
    expect(state.get('h2').text()).toBe('No use cases yet')
    expect(state.get('button').text()).toContain('Create new use case')
    await state.get('button').trigger('click')
    expect(wrapper.emitted('navigate')).toEqual([['use-cases/create']])
  })

  it('shows the empty-catalogue message when there are no records', async () => {
    vi.mocked(getEffectiveCapabilities).mockResolvedValue({
      resource_type: 'use_case',
      create: false,
    })
    mockUseCaseApi([])
    const wrapper = mount(UseCasesOverview, {
      props: { currentUser: { ...adminUser, id: 3, role: 'guest' } },
    })
    wrappers.push(wrapper)
    await flushPromises()

    expect(wrapper.get('.use-cases-state h2').text()).toBe('No use cases yet')
    expect(wrapper.get('.use-cases-state').text()).toContain('once they are added')
    expect(wrapper.find('.use-cases-state button').exists()).toBe(false)
    expect(wrapper.find('.use-case-card').exists()).toBe(false)
    expect(wrapper.find('button.create-button').exists()).toBe(false)
  })

  it('opens the use-case inspiration assistant for signed-in users and restores focus on close', async () => {
    const { fetchMock } = mockUseCaseApi(makeUseCases(1))
    vi.mocked(getEffectiveCapabilities).mockResolvedValue({
      resource_type: 'use_case',
      create: false,
    })
    const wrapper = mount(UseCasesOverview, {
      props: { currentUser: adminUser },
      global: {
        stubs: {
          AgentPage: {
            props: ['compact', 'compactScope', 'currentUserId'],
            emits: ['close', 'navigate'],
            template:
              '<div data-testid="assistant" :data-scope="compactScope" :data-compact="compact"><button @click="$emit(\'close\')">Close assistant</button></div>',
          },
        },
      },
      attachTo: document.body,
    })
    wrappers.push(wrapper)
    await flushPromises()

    const launcher = wrapper.get('button[aria-label="Ask AI for use case inspiration"]')
    expect(fetchMock).toHaveBeenCalled()
    expect(wrapper.find('[data-testid="assistant"]').exists()).toBe(false)
    await launcher.trigger('click')
    expect(wrapper.get('[data-testid="assistant"]').attributes('data-scope')).toBe('use-case')
    expect(wrapper.get('[data-testid="assistant"]').attributes('data-compact')).toBeDefined()
    await wrapper.get('[data-testid="assistant"] button').trigger('click')
    await flushPromises()
    expect(wrapper.find('[data-testid="assistant"]').exists()).toBe(false)
    expect(document.activeElement).toBe(launcher.element)
  })

  it('applies OR within filters and AND across categories before counting and paging', async () => {
    const records = makeUseCases(30)
    records.forEach((record, index) => {
      record.domain_id = index % 2 ? 20 : 10
    })
    const { requests } = mockUseCaseApi(records)
    const wrapper = mountOverview()
    await flushPromises()
    await wrapper.get('.metadata-pagination nav button:last-of-type').trigger('click')
    await flushPromises()

    await applyFilter(wrapper, 'domain', ['10', '20'])
    expect(wrapper.get('#use-cases-domain-trigger').text()).toContain('Selected domains · 2')
    expect(wrapper.get('#use-case-results-title').text()).toBe('30 use cases')
    expect(requests[requests.length - 1]?.searchParams.get('offset')).toBe('0')
    await applyFilter(wrapper, 'status', ['active'])
    await applyFilter(wrapper, 'type', ['offensive'])
    expect(wrapper.get('#use-case-results-title').text()).toBe('15 use cases')
    expect(wrapper.findAll('.use-case-card')).toHaveLength(6)
    await wrapper.get('.metadata-pagination nav button:last-of-type').trigger('click')
    await flushPromises()
    expect(wrapper.findAll('.use-case-card')).toHaveLength(6)
    expect(requests[requests.length - 1]?.searchParams.getAll('domain_ids')).toEqual(['10', '20'])
    expect(requests[requests.length - 1]?.searchParams.getAll('statuses')).toEqual(['active'])
    expect(requests[requests.length - 1]?.searchParams.getAll('types')).toEqual(['offensive'])

    await wrapper.get('input#use-cases-search').setValue('Use Case 29')
    await new Promise((resolve) => setTimeout(resolve, 300))
    await flushPromises()
    expect(wrapper.get('#use-case-results-title').text()).toBe('1 use case')
    await wrapper.get('button[aria-label="Clear search"]').trigger('click')
    await new Promise((resolve) => setTimeout(resolve, 300))
    await flushPromises()
    expect(wrapper.get('#use-case-results-title').text()).toBe('15 use cases')
    expect(requests.filter((url) => url.pathname === '/api/domains')).toHaveLength(1)
  })

  it('shows a filtered empty state and clears every filter without resetting sort', async () => {
    const { requests } = mockUseCaseApi(makeUseCases(3))
    const wrapper = mountOverview()
    await flushPromises()
    await chooseSelectOption(wrapper, 'use-case-sort', 'Name (Z-A)')
    await applyFilter(wrapper, 'domain', ['10'])
    await applyFilter(wrapper, 'type', ['defensive'])
    await applyFilter(wrapper, 'status', ['retired'])
    expect(wrapper.get('.use-cases-state h2').text()).toBe('No use cases match your filters')
    expect(wrapper.get('.use-cases-state p').text()).toBe(
      'Try another search or clear your filters.',
    )
    expect(wrapper.get('#use-case-results-title').text()).toBe('0 use cases')

    await wrapper.get('.use-cases-state button').trigger('click')
    await flushPromises()
    expect(wrapper.get('#use-case-results-title').text()).toBe('3 use cases')
    expect(requests[requests.length - 1]?.searchParams.get('sort')).toBe('name-desc')
    for (const key of ['domain_ids', 'statuses', 'types'])
      expect(requests[requests.length - 1]?.searchParams.has(key)).toBe(false)
    expect(wrapper.get('.marketplace-filter-bar__clear-all').attributes('disabled')).toBeDefined()
  })

  it('surfaces API errors and retries without losing selected filters', async () => {
    const { fetchMock } = mockUseCaseApi(makeUseCases(3))
    const wrapper = mountOverview()
    await flushPromises()
    fetchMock.mockResolvedValueOnce(jsonResponse(500, { detail: 'Unavailable' }))
    await applyFilter(wrapper, 'type', ['offensive'])
    expect(wrapper.get('[role="alert"]').text()).toBe('Unavailable')
    expect(wrapper.get('.marketplace-filter-bar__clear-all').attributes('disabled')).toBeUndefined()
    expect(wrapper.get('#use-cases-search').attributes('disabled')).toBeUndefined()
    await wrapper.get('.use-cases-state button').trigger('click')
    await flushPromises()
    expect(wrapper.get('#use-cases-type-trigger').text()).toContain('Type · 1')
    expect(wrapper.get('#use-case-results-title').text()).toBe('2 use cases')
  })

  it('ignores older search responses after the query changes', async () => {
    const { fetchMock } = mockUseCaseApi(makeUseCases(14))
    const wrapper = mountOverview()
    await flushPromises()
    let finishOldSearch: ((response: Response) => void) | undefined
    fetchMock.mockImplementationOnce(
      () =>
        new Promise<Response>((resolve) => {
          finishOldSearch = resolve
        }),
    )
    await wrapper.get('#use-cases-search').setValue('Use Case 01')
    await new Promise((resolve) => setTimeout(resolve, 300))
    await wrapper.get('#use-cases-search').setValue('Use Case 14')
    await new Promise((resolve) => setTimeout(resolve, 300))
    await flushPromises()
    expect(wrapper.get('.use-case-card h3').text()).toBe('Use Case 14')

    finishOldSearch?.(jsonResponse(200, { items: makeUseCases(1), total: 1 }))
    await flushPromises()
    expect(wrapper.get('.use-case-card h3').text()).toBe('Use Case 14')
    expect(wrapper.get('#use-case-results-title').text()).toBe('1 use case')
  })
})

describe('Use Case portfolio presentation', () => {
  it('renders server KPIs and independent quantitative, qualitative and absent values', async () => {
    // Stored benefits and server metrics remain separate from strategic importance and DQ.
    mockUseCaseApi(makeUseCases(8))
    const wrapper = mountOverview()
    await flushPromises()
    expect(wrapper.get('.portfolio-kpis').text()).toContain('8Use Cases')
    expect(wrapper.get('.portfolio-kpis').text()).toContain('€800K')
    expect(wrapper.get('.portfolio-kpis').text()).toContain('Partial')
    const cards = wrapper.findAll('.use-case-card')
    expect(cards[0]?.text()).toContain('Critical')
    expect(cards[0]?.text()).toContain('€800K/year')
    expect(cards[1]?.text()).toContain('Better customer experience')
    expect(cards[2]?.text()).toContain('Business value not registered')
    expect(cards[2]?.text()).toContain('Not yet assessed')
    expect(cards[0]?.text()).toContain('3 Data Products')
    expect(cards[0]?.text()).toContain('DQ healthy')
  })

  it('paginates 50 list rows while keeping cards at six and resetting pages on view changes', async () => {
    const { requests } = mockUseCaseApi(makeUseCases(51))
    const wrapper = mountOverview()
    await flushPromises()
    await wrapper.get('.metadata-pagination nav button:last-child').trigger('click')
    await flushPromises()
    expect(wrapper.text()).toContain('Showing 7–12 of 51')

    await wrapper.get('.portfolio-view button:last-child').trigger('click')
    await flushPromises()
    expect(wrapper.findAll('table thead th')).toHaveLength(8)
    expect(wrapper.findAll('table tbody tr')).toHaveLength(50)
    expect(requests[requests.length - 1]?.searchParams.get('limit')).toBe('50')
    expect(requests[requests.length - 1]?.searchParams.get('offset')).toBe('0')
    expect(wrapper.text()).toContain('Showing 1–50 of 51')
    expect(wrapper.get('.metadata-pagination [aria-current="page"]').text()).toBe('1')
    expect(
      wrapper.get('.metadata-pagination nav button:first-child').attributes('disabled'),
    ).toBeDefined()

    const before = requests.length
    await wrapper.get('.portfolio-view button:last-child').trigger('click')
    await flushPromises()
    expect(requests).toHaveLength(before)

    await wrapper.get('.metadata-pagination nav button:last-child').trigger('click')
    await flushPromises()
    expect(wrapper.findAll('table tbody tr')).toHaveLength(1)
    expect(requests[requests.length - 1]?.searchParams.get('offset')).toBe('50')
    expect(wrapper.text()).toContain('Showing 51–51 of 51')
    expect(
      wrapper.get('.metadata-pagination nav button:last-child').attributes('disabled'),
    ).toBeDefined()

    await wrapper.get('.metadata-pagination nav button:first-child').trigger('click')
    await flushPromises()
    expect(wrapper.findAll('table tbody tr')).toHaveLength(50)
    await chooseSelectOption(wrapper, 'use-case-sort', 'Name (Z-A)')
    await applyFilter(wrapper, 'status', ['active'])
    await wrapper.get('.portfolio-view button:first-child').trigger('click')
    await flushPromises()
    expect(wrapper.findAll('.use-case-card')).toHaveLength(6)
    expect(wrapper.text()).toContain('Showing 1–6 of 51')
    expect(requests[requests.length - 1]?.searchParams.get('limit')).toBe('6')
    expect(requests[requests.length - 1]?.searchParams.get('offset')).toBe('0')
    expect(requests[requests.length - 1]?.searchParams.get('sort')).toBe('name-desc')
    expect(requests[requests.length - 1]?.searchParams.getAll('statuses')).toEqual(['active'])
  })

  it('restores a bookmarked list page using 50-row offsets', async () => {
    const originalUrl = window.location.href
    window.history.replaceState(null, '', '#use-cases?view=list&page=2')
    try {
      const { requests } = mockUseCaseApi(makeUseCases(51))
      const wrapper = mountOverview()
      await flushPromises()
      expect(requests[0]?.searchParams.get('limit')).toBe('50')
      expect(requests[0]?.searchParams.get('offset')).toBe('50')
      expect(wrapper.findAll('table tbody tr')).toHaveLength(1)
      expect(wrapper.text()).toContain('Showing 51–51 of 51')
    } finally {
      window.history.replaceState(null, '', originalUrl)
    }
  })

  it('sends strategic and DQ filter dimensions, exposes selected chips and resets paging', async () => {
    // Additional selections stay inspectable when More filters is closed.
    const { requests } = mockUseCaseApi(makeUseCases(14))
    const wrapper = mountOverview()
    await flushPromises()
    await wrapper.get('.metadata-pagination nav button:last-child').trigger('click')
    await flushPromises()
    await applyFilter(wrapper, 'importance', ['critical'])
    expect(requests[requests.length - 1]?.searchParams.getAll('strategic_importances')).toEqual([
      'critical',
    ])
    expect(requests[requests.length - 1]?.searchParams.get('offset')).toBe('0')
    await applyFilter(wrapper, 'quality', ['healthy'])
    expect(requests[requests.length - 1]?.searchParams.getAll('quality_statuses')).toEqual([
      'healthy',
    ])
    expect(wrapper.get('.portfolio-active-filters').text()).toContain(
      'Data Quality exposure: DQ healthy',
    )
    await wrapper.get('.portfolio-active-filters button').trigger('click')
    await flushPromises()
    expect(requests[requests.length - 1]?.searchParams.has('quality_statuses')).toBe(false)
  })

  it('reserves initial KPI and card space while the portfolio request is pending', async () => {
    // Initial placeholders occupy the result area without inventing numeric portfolio facts.
    const { fetchMock } = mockUseCaseApi(makeUseCases(1))
    fetchMock.mockImplementationOnce(() => new Promise<Response>(() => {}))
    const wrapper = mountOverview()
    await flushPromises()
    expect(wrapper.findAll('.portfolio-number-skeleton')).toHaveLength(4)
    expect(wrapper.findAll('.portfolio-skeleton')).toHaveLength(6)
  })
})
