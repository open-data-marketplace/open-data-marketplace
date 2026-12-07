import { enableAutoUnmount, flushPromises, mount } from '@vue/test-utils'
import { afterEach, describe, expect, it, vi } from 'vitest'
import type { User } from '../../services/auth'
import type { DataUseContractOverviewItem } from '../../services/dataUseContracts'
import DataUseContractsOverview from './DataUseContractsOverview.vue'
import { chooseSelectOption } from '../../testUtils'

enableAutoUnmount(afterEach)
const user: User = {
  id: 7,
  username: 'alex',
  firstname: 'Alex',
  lastname: 'Example',
  email: 'alex@example.test',
  role: 'admin',
  is_disabled: false,
  roles_and_responsibilities: [],
}
const contract: DataUseContractOverviewItem = {
  id: 12,
  reference: 'DUC-0012',
  purpose: 'Predict churn',
  status: 'proposed',
  use_case_activity: { id: 21, name: 'Validate information', description: 'Check input data' },
  use_case: { id: 42, name: 'Churn Prediction', description: 'Predict customer churn' },
  data_products: [
    {
      id: 4,
      name: 'Customer Master',
      description: 'Reliable customer profile and identity data.',
      domain: { id: 1, name: 'Customer' },
      asset_overview: [
        { asset_type: 'database', label: 'Database', count: 2 },
        { asset_type: 'table', label: 'Table', count: 18 },
      ],
    },
    {
      id: 5,
      name: 'Policy Data',
      description: 'Current and historical policy records.',
      domain: { id: 2, name: 'Insurance' },
      asset_overview: [],
    },
    {
      id: 6,
      name: 'Claims Data',
      description: 'Claims and settlement information.',
      domain: { id: 2, name: 'Insurance' },
      asset_overview: [],
    },
  ],
  submitted_by: { id: 7, display_name: 'Alex Example' },
  submitted_at: '2026-10-16T08:52:00Z',
  start_date: '2026-11-01',
  end_date: null,
  approval_summary: { total: 3, pending: 2, approved: 1, rejected: 0 },
  pending_reviews: [
    {
      data_product_id: 4,
      data_product_name: 'Customer Master',
      data_product_owner: { id: 2, display_name: 'Jamie Owner' },
    },
    {
      data_product_id: 6,
      data_product_name: 'Claims Data',
      data_product_owner: { id: 2, display_name: 'Jamie Owner' },
    },
  ],
}

const page = (items = [contract]) => ({
  items,
  total: items.length,
  page: 1,
  page_size: 10,
  total_pages: items.length ? 1 : 0,
})
const summary = {
  total: 12,
  proposed: 5,
  approved: 4,
  rejected: 2,
  implemented: 1,
  my_reviews: 2,
  my_requests: 4,
}
function setupFetch(
  options: {
    item?: DataUseContractOverviewItem
    empty?: boolean
    outOfRange?: boolean
    failed?: boolean
    metadataFailed?: boolean
    summaryFailed?: boolean
    deferred?: Promise<Response>
    summaryDeferred?: Promise<Response>
    deleteResponse?: Promise<Response>
  } = {},
) {
  const fetch = vi.fn((input: RequestInfo | URL, init?: RequestInit) => {
    const url = new URL(String(input), 'http://localhost')
    if (url.pathname === '/api/data-use-contracts/12' && init?.method === 'DELETE')
      return options.deleteResponse ?? Promise.resolve(new Response(null, { status: 204 }))
    if (url.pathname === '/api/data-use-contracts') {
      if (options.deferred) return options.deferred
      if (options.failed)
        return Promise.resolve(Response.json({ detail: 'Contracts unavailable.' }, { status: 503 }))
      return Promise.resolve(
        Response.json(
          options.outOfRange
            ? { ...page([]), total: 12 }
            : page(options.empty ? [] : [options.item ?? contract]),
        ),
      )
    }
    if (url.pathname === '/api/data-use-contracts/summary') {
      if (options.summaryDeferred) return options.summaryDeferred
      return Promise.resolve(
        options.summaryFailed
          ? Response.json({ detail: 'Summary unavailable.' }, { status: 503 })
          : Response.json(summary),
      )
    }
    if (options.metadataFailed)
      return Promise.resolve(
        Response.json({ detail: 'Filter choices unavailable.' }, { status: 503 }),
      )
    if (url.pathname === '/api/domains')
      return Promise.resolve(Response.json([{ id: 1, name: 'Customer' }]))
    if (url.pathname === '/api/use-cases')
      return Promise.resolve(Response.json({ items: [contract.use_case], total: 1 }))
    throw new Error(`Unexpected request: ${url}`)
  })
  vi.stubGlobal('fetch', fetch)
  return fetch
}
const urls = (fetch: ReturnType<typeof setupFetch>) =>
  fetch.mock.calls.map(([input]) => new URL(String(input), 'http://localhost'))
afterEach(() => {
  vi.unstubAllGlobals()
  vi.useRealTimers()
})

describe('DataUseContractsOverview', () => {
  it('shares keyboard activation without intercepting browser shortcuts or dropping queue filters', async () => {
    // Reviewers can change queue by keyboard while retaining their search and domain scope.
    setupFetch()
    const wrapper = mount(DataUseContractsOverview, {
      props: { mode: 'catalog', currentUser: user, routeQuery: 'search=Customer&domain_id=2' },
      attachTo: document.body,
    })
    await flushPromises()
    const first = wrapper.get('#duc-tab-all')
    await first.trigger('keydown', { key: 'ArrowRight', altKey: true })
    expect(wrapper.emitted('navigate')).toBeUndefined()
    await first.trigger('keydown', { key: 'ArrowRight' })
    expect(document.activeElement?.id).toBe('duc-tab-reviews')
    const destination = wrapper.emitted('navigate')?.slice(-1)[0]?.[0]
    expect(destination).toContain('view=reviews')
    expect(destination).toContain('search=Customer')
    expect(destination).toContain('domain_id=2')
    // Route ownership remains with the parent; accepting navigation updates the shared selected state.
    await wrapper.setProps({ routeQuery: String(destination).split('?')[1] })
    await flushPromises()
    expect(wrapper.get('#duc-tab-reviews').attributes('aria-selected')).toBe('true')
    expect(wrapper.get('#duc-results').attributes('aria-labelledby')).toBe('duc-tab-reviews')
    await wrapper.get('#duc-tab-reviews').trigger('keydown', { key: 'End' })
    expect(document.activeElement?.id).toBe('duc-tab-approved')
  })
  it.each(['catalog', 'my-requests', 'admin'] as const)(
    'uses exact tree selections in %s listings',
    async (mode) => {
      // All listing modes keep the existing scalar URL and server filters.
      const fetch = setupFetch()
      const original = fetch.getMockImplementation()!
      fetch.mockImplementation((input, init) => {
        if (new URL(String(input), 'http://localhost').pathname === '/api/domains')
          return Promise.resolve(
            Response.json([
              { id: 10, name: 'International' },
              { id: 11, name: 'Belgium', parent_domain_id: 10 },
            ]),
          )
        return original(input, init)
      })
      const wrapper = mount(DataUseContractsOverview, {
        props: { mode, currentUser: user, routeQuery: 'page=3' },
      })
      await flushPromises()
      await chooseSelectOption(wrapper, 'duc-domain', 'Belgium')
      const route =
        mode === 'my-requests'
          ? 'requests'
          : mode === 'admin'
            ? 'admin/data-use-contracts'
            : 'data-use-contracts'
      expect(wrapper.emitted('navigate')?.slice(-1)[0]).toEqual([`${route}?domain_id=11`])
      await wrapper.setProps({ routeQuery: 'domain_id=11' })
      await flushPromises()
      const request = urls(fetch)
        .filter((url) => url.pathname === '/api/data-use-contracts')
        .slice(-1)[0]
      expect(request.searchParams.getAll('domain_id')).toEqual(['11'])
      expect(request.searchParams.has('domain_ids')).toBe(false)
      await chooseSelectOption(wrapper, 'duc-domain', 'All domains')
      expect(wrapper.emitted('navigate')?.slice(-1)[0]).toEqual([route])
    },
  )

  it.each(['guest', 'central_data_steward'] as const)(
    'hides deletion from %s readers',
    async (role) => {
      setupFetch()
      const wrapper = mount(DataUseContractsOverview, {
        props: { mode: 'catalog', currentUser: { ...user, role }, routeQuery: '' },
      })
      await flushPromises()
      expect(wrapper.find('[aria-label="Delete DUC-0012"]').exists()).toBe(false)
    },
  )

  it('requires confirmation and refreshes rows and summary after deletion', async () => {
    const fetch = setupFetch()
    const wrapper = mount(DataUseContractsOverview, {
      props: { mode: 'catalog', currentUser: user, routeQuery: '' },
    })
    await flushPromises()
    await wrapper.get('[aria-label="Delete DUC-0012"]').trigger('click')
    expect(wrapper.get('dialog').text()).toContain('DUC-0012')
    expect(wrapper.get('dialog').text()).toContain('Churn Prediction')
    expect(fetch.mock.calls.filter(([, init]) => init?.method === 'DELETE')).toHaveLength(0)
    await wrapper.get('dialog [autofocus]').trigger('click')
    expect(wrapper.find('dialog').exists()).toBe(false)
    expect(fetch.mock.calls.filter(([, init]) => init?.method === 'DELETE')).toHaveLength(0)
    await wrapper.get('[aria-label="Delete DUC-0012"]').trigger('click')
    await wrapper.get('dialog .tag-button--danger').trigger('click')
    await flushPromises()
    expect(fetch.mock.calls.filter(([, init]) => init?.method === 'DELETE')).toHaveLength(1)
    expect(wrapper.find('dialog').exists()).toBe(false)
    expect(wrapper.text()).toContain('DUC-0012 was deleted.')
    expect(urls(fetch).filter((url) => url.pathname === '/api/data-use-contracts')).toHaveLength(2)
    expect(urls(fetch).filter((url) => url.pathname.endsWith('/summary'))).toHaveLength(2)
  })

  it('prevents duplicate deletion and retains the confirmation on API failure', async () => {
    let respond!: (response: Response) => void
    const fetch = setupFetch({
      deleteResponse: new Promise<Response>((resolve) => {
        respond = resolve
      }),
    })
    const wrapper = mount(DataUseContractsOverview, {
      props: { mode: 'catalog', currentUser: user, routeQuery: '' },
    })
    await flushPromises()
    await wrapper.get('[aria-label="Delete DUC-0012"]').trigger('click')
    await wrapper.get('dialog .tag-button--danger').trigger('click')
    expect(wrapper.get('dialog .tag-button--danger').attributes('disabled')).toBeDefined()
    expect(wrapper.get('dialog [autofocus]').attributes('disabled')).toBeDefined()
    respond(Response.json({ detail: 'Referenced contract cannot be deleted.' }, { status: 409 }))
    await flushPromises()
    expect(wrapper.get('dialog [role="alert"]').text()).toBe(
      'Referenced contract cannot be deleted.',
    )
    expect(wrapper.get('tbody').text()).toContain('DUC-0012')
    expect(fetch.mock.calls.filter(([, init]) => init?.method === 'DELETE')).toHaveLength(1)
  })

  it('returns to the previous filtered page when deleting the last row', async () => {
    setupFetch()
    const wrapper = mount(DataUseContractsOverview, {
      props: { mode: 'catalog', currentUser: user, routeQuery: 'status=proposed&page=2' },
    })
    await flushPromises()
    await wrapper.get('[aria-label="Delete DUC-0012"]').trigger('click')
    await wrapper.get('dialog .tag-button--danger').trigger('click')
    await flushPromises()
    expect(wrapper.emitted('navigate')).toEqual([['data-use-contracts?status=proposed']])
  })

  it.each([
    ['catalog', 'Data use contracts'],
    ['admin', 'Data use contracts'],
    ['my-requests', 'My requests'],
  ] as const)('shares the illustrated contract hero in %s mode', async (mode, title) => {
    setupFetch()
    const wrapper = mount(DataUseContractsOverview, {
      props: { mode, currentUser: user, routeQuery: '' },
    })
    await flushPromises()
    const hero = wrapper.get('.duc-overview > .entity-hero--bleed')
    expect(hero.attributes('data-hero-family')).toBe('data-use-contract')
    expect(hero.attributes('data-hero-variant')).toBe('graphical')
    expect(hero.get('.app-breadcrumb [aria-current="page"]').text()).toBe(title)
    expect(hero.get('h1').text()).toBe(title)
    const icon = hero.get('.marketplace-page-header__leading .entity-hero-icon')
    expect(icon.classes()).toEqual(
      expect.arrayContaining(['entity-icon', 'entity-icon--soft', 'entity-icon--xl']),
    )
    expect(icon.attributes('data-entity-icon')).toBe('scroll-text')
    expect(icon.attributes('aria-hidden')).toBe('true')
    expect(icon.attributes('style')).toContain('var(--entity-data-use-contract-color)')
    expect(wrapper.findAll('h1')).toHaveLength(1)
    expect(wrapper.findAll('.app-breadcrumb')).toHaveLength(1)
    await hero.get('.domains-hero__actions button').trigger('click')
    expect(wrapper.emitted('navigate')).toEqual([['data-use-contracts/request']])
  })

  it('keeps the denied state outside the branded contract hero', async () => {
    const fetch = setupFetch()
    const wrapper = mount(DataUseContractsOverview, {
      props: { mode: 'catalog', currentUser: { ...user, id: 0 }, routeQuery: '' },
    })
    await flushPromises()
    expect(wrapper.get('h1').text()).toBe('Access denied')
    expect(wrapper.get('.app-breadcrumb [aria-current="page"]').text()).toBe('Data use contracts')
    expect(wrapper.find('.entity-hero').exists()).toBe(false)
    expect(wrapper.find('.duc-stats').exists()).toBe(false)
    expect(fetch).not.toHaveBeenCalled()
  })

  it('renders API-backed overview, summary, real reviewers and links contracts to details', async () => {
    const fetch = setupFetch()
    const wrapper = mount(DataUseContractsOverview, {
      props: { mode: 'admin', currentUser: user, routeQuery: '' },
    })
    await flushPromises()
    expect(wrapper.get('h1').text()).toBe('Data use contracts')
    expect(wrapper.get('.marketplace-page-header').attributes('data-entity-theme')).toBe(
      'data_use_contract',
    )
    expect(wrapper.get('.duc-stats').text()).toContain('12')
    expect(wrapper.get('tbody').text()).toContain('DUC-0012')
    expect(wrapper.get('tbody').text()).toContain('Pending')
    expect(wrapper.get('tbody').text()).not.toContain('proposed')
    expect(wrapper.findAll('.duc-chips .duc-chip')).toHaveLength(3)
    expect(wrapper.get('tbody').text()).toContain('No historical ODCS')
    expect(wrapper.get('tbody progress').attributes('value')).toBe('1')
    expect(wrapper.get('a[href="#use-cases/42"]').text()).toBe('Churn Prediction')
    expect(wrapper.get('a[href="#data-use-contracts/12"]').text()).toBe('DUC-0012')
    expect(wrapper.get('thead').text()).toContain('ODCS / approved scope')
    expect(wrapper.get('th[aria-sort="descending"]').text()).toContain('Last activity')
    expect(urls(fetch).filter((url) => url.pathname === '/api/data-use-contracts')).toHaveLength(1)
    expect(urls(fetch).filter((url) => url.pathname.endsWith('/summary'))).toHaveLength(1)
  })

  it('scopes rows and statistics at the API boundary and ignores URL requester manipulation', async () => {
    const fetch = setupFetch()
    const wrapper = mount(DataUseContractsOverview, {
      props: {
        mode: 'my-requests',
        currentUser: user,
        routeQuery: 'submitted_by_user_id=999&requested_by_me=false',
      },
    })
    await flushPromises()
    expect(wrapper.get('h1').text()).toBe('My requests')
    expect(wrapper.get('.marketplace-page-header').attributes('data-entity-theme')).toBe(
      'data_use_contract',
    )
    expect(wrapper.get('.duc-overview').classes()).not.toContain('container')
    expect(
      wrapper.get('.duc-overview__content').element.closest('.marketplace-page-frame__content'),
    ).not.toBeNull()
    expect(wrapper.get('thead').text()).not.toContain('Submitted by')
    for (const url of urls(fetch).filter((url) =>
      url.pathname.startsWith('/api/data-use-contracts'),
    )) {
      expect(url.searchParams.get('requested_by_me')).toBe('true')
      expect(url.searchParams.has('submitted_by_user_id')).toBe(false)
    }
    expect(wrapper.find('[aria-label="Requester"]').exists()).toBe(false)
  })

  it('lets guests browse the shared catalogue through the legacy overview route', async () => {
    const fetch = setupFetch()
    const wrapper = mount(DataUseContractsOverview, {
      props: {
        mode: 'admin',
        currentUser: { ...user, role: 'guest' },
        routeQuery: '',
      },
    })
    await flushPromises()
    expect(wrapper.get('h1').text()).toBe('Data use contracts')
    expect(fetch).toHaveBeenCalled()
    expect(wrapper.text()).not.toContain('Access denied')
  })

  it('shows an actionable empty state for My requests', async () => {
    setupFetch({ empty: true })
    const wrapper = mount(DataUseContractsOverview, {
      props: { mode: 'my-requests', currentUser: user, routeQuery: '' },
    })
    await flushPromises()
    expect(wrapper.text()).toContain('You have not requested any data use contracts yet.')
    expect(wrapper.find('table').exists()).toBe(false)
    await wrapper.get('.duc-state button').trigger('click')
    expect(wrapper.emitted('navigate')?.slice(-1)[0]).toEqual(['data-use-contracts/request'])
  })

  it('surfaces failures and retries instead of displaying an empty result', async () => {
    const options = { failed: true }
    setupFetch(options)
    const wrapper = mount(DataUseContractsOverview, {
      props: { mode: 'admin', currentUser: user, routeQuery: '' },
    })
    await flushPromises()
    expect(wrapper.get('[role="alert"]').text()).toBe('Contracts unavailable.')
    expect(wrapper.text()).not.toContain('No data use contracts found')
    options.failed = false
    await wrapper.get('.duc-state button').trigger('click')
    await flushPromises()
    expect(wrapper.get('tbody').text()).toContain('DUC-0012')
  })

  it('debounces search, resets pagination and uses only server-side result filtering', async () => {
    vi.useFakeTimers()
    const fetch = setupFetch()
    const wrapper = mount(DataUseContractsOverview, {
      props: { mode: 'admin', currentUser: user, routeQuery: 'page=3&status=proposed' },
    })
    await flushPromises()
    await wrapper.get('#duc-search').setValue('Customer')
    await vi.advanceTimersByTimeAsync(249)
    expect(wrapper.emitted('navigate')).toBeUndefined()
    await vi.advanceTimersByTimeAsync(1)
    expect(wrapper.emitted('navigate')?.slice(-1)[0]).toEqual([
      'admin/data-use-contracts?search=Customer&status=proposed',
    ])
    await wrapper.setProps({ routeQuery: 'search=Customer&status=proposed' })
    await flushPromises()
    const request = urls(fetch)
      .filter((url) => url.pathname === '/api/data-use-contracts')
      .slice(-1)[0]
    expect(request?.searchParams.get('page')).toBe('1')
    expect(request?.searchParams.get('status')).toBe('proposed')
    expect(request?.searchParams.get('search')).toBe('Customer')
    expect(wrapper.get('tbody').text()).toContain('DUC-0012')
    expect(urls(fetch).filter((url) => url.pathname.endsWith('/summary'))).toHaveLength(1)
  })

  it('ignores older row and summary responses when switching scopes', async () => {
    let resolve!: (response: Response) => void
    let resolveSummary!: (response: Response) => void
    const options = {
      deferred: new Promise<Response>((done) => {
        resolve = done
      }) as Promise<Response> | undefined,
      summaryDeferred: new Promise<Response>((done) => {
        resolveSummary = done
      }) as Promise<Response> | undefined,
    }
    setupFetch(options)
    const wrapper = mount(DataUseContractsOverview, {
      props: { mode: 'admin', currentUser: user, routeQuery: '' },
    })
    await flushPromises()
    options.deferred = undefined
    options.summaryDeferred = undefined
    await wrapper.setProps({ mode: 'my-requests' })
    await flushPromises()
    resolve(Response.json(page([{ ...contract, reference: 'STALE-ADMIN' }])))
    resolveSummary(Response.json({ ...summary, total: 9999 }))
    await flushPromises()
    expect(wrapper.get('tbody').text()).toContain('DUC-0012')
    expect(wrapper.text()).not.toContain('STALE-ADMIN')
    expect(wrapper.get('.duc-stats').text()).not.toContain('9999')
  })

  it('announces unavailable statistics and filter choices with independent retries', async () => {
    const options = { summaryFailed: true, metadataFailed: true }
    setupFetch(options)
    const wrapper = mount(DataUseContractsOverview, {
      props: { mode: 'admin', currentUser: user, routeQuery: '' },
    })
    await flushPromises()
    expect(wrapper.findAll('[role="alert"]')).toHaveLength(2)
    expect(wrapper.get('#duc-domain-trigger').attributes('disabled')).toBeDefined()
    expect(wrapper.get('tbody').text()).toContain('DUC-0012')
    options.summaryFailed = false
    options.metadataFailed = false
    for (const button of wrapper.findAll('.duc-notice button')) await button.trigger('click')
    await flushPromises()
    expect(wrapper.findAll('[role="alert"]')).toHaveLength(0)
    expect(wrapper.get('#duc-domain-trigger').attributes('disabled')).toBeUndefined()
    expect(wrapper.get('.duc-stats').text()).toContain('12')
  })

  it('restores URL state and resets page on sort or clearing filters', async () => {
    const fetch = setupFetch()
    const wrapper = mount(DataUseContractsOverview, {
      props: {
        mode: 'my-requests',
        currentUser: user,
        routeQuery:
          'search=Customer&status=approved&use_case_id=42&domain_id=1&page=3&sort_by=start_date&sort_direction=asc',
      },
    })
    await flushPromises()
    expect(wrapper.get<HTMLInputElement>('#duc-search').element.value).toBe('Customer')
    expect(wrapper.get('#duc-status').text()).toBe('Approved')
    const request = urls(fetch).find((url) => url.pathname === '/api/data-use-contracts')
    expect(request?.searchParams.get('page')).toBe('3')
    expect(request?.searchParams.get('sort_direction')).toBe('asc')
    const sortButton = wrapper
      .findAll('th button')
      .find((button) => button.text().includes('Last activity'))
    await sortButton?.trigger('click')
    expect(wrapper.emitted('navigate')?.slice(-1)[0]).toEqual([
      'requests?search=Customer&status=approved&use_case_id=42&domain_id=1',
    ])
    await wrapper.get('.duc-filter-bar > button').trigger('click')
    expect(wrapper.emitted('navigate')?.slice(-1)[0]).toEqual([
      'requests?sort_by=start_date&sort_direction=asc',
    ])
  })

  it('offers the first page without claiming the requester has no contracts on an out-of-range page', async () => {
    setupFetch({ outOfRange: true })
    const wrapper = mount(DataUseContractsOverview, {
      props: { mode: 'my-requests', currentUser: user, routeQuery: 'page=8' },
    })
    await flushPromises()
    expect(wrapper.text()).toContain('No data use contracts on this page')
    expect(wrapper.text()).not.toContain('You have not requested any')
    expect(wrapper.find('.metadata-pagination').exists()).toBe(false)
    await wrapper.get('.duc-state .text-link').trigger('click')
    expect(wrapper.emitted('navigate')?.slice(-1)[0]).toEqual(['requests'])
  })
  it('renders effective approval separately from an actionable amendment and scopes task views at the API', async () => {
    // The signed-in reviewer sees backend capabilities; a current proposal never relabels the authorized output.
    const fetch = setupFetch({
      item: {
        ...contract,
        requires_my_review: true,
        review_data_product_id: 4,
        odcs: {
          current: {
            revision_number: 8,
            validation_status: 'valid',
            table_count: 12,
            projected_column_count: 68,
          },
          effective: {
            revision_number: 6,
            validation_status: 'valid',
            table_count: 8,
            projected_column_count: 42,
          },
          workflow_state: 'under_amendment',
          addendum_count: 2,
        },
      },
    })
    const wrapper = mount(DataUseContractsOverview, {
      props: {
        mode: 'catalog',
        currentUser: user,
        routeQuery: 'view=reviews&odcs_state=under_amendment&search=Customer',
      },
    })
    await flushPromises()
    expect(wrapper.get('tbody').text()).toContain('Current R8')
    expect(wrapper.get('tbody').text()).toContain('8 tables / 42 cols')
    expect(wrapper.get('tbody').text()).toContain('2 addendums')
    expect(wrapper.get('.duc-row-action').attributes('href')).toBe(
      '#data-use-contracts/12?section=data-contract&review_product_id=4',
    )
    const url = urls(fetch).find((url) => url.pathname === '/api/data-use-contracts')
    expect(url?.searchParams.get('pending_my_approval')).toBe('true')
    expect(url?.searchParams.get('odcs_state')).toBe('under_amendment')
    await wrapper.get('#duc-tab-requests').trigger('click')
    expect(wrapper.emitted('navigate')?.slice(-1)[0]?.[0]).toContain('view=requests')
    expect(wrapper.emitted('navigate')?.slice(-1)[0]?.[0]).toContain('search=Customer')
    await wrapper.setProps({ routeQuery: 'view=requests' })
    await flushPromises()
    expect(
      urls(fetch)
        .filter((url) => url.pathname === '/api/data-use-contracts')
        .slice(-1)[0]
        ?.searchParams.get('requested_by_me'),
    ).toBe('true')
    await wrapper.setProps({ routeQuery: 'view=approved' })
    await flushPromises()
    expect(
      urls(fetch)
        .filter((url) => url.pathname === '/api/data-use-contracts')
        .slice(-1)[0]
        ?.searchParams.get('status'),
    ).toBe('approved')
  })
  it('opens the shared review queue from the standalone personal route', async () => {
    // Personal requester scope must not swallow the banner's review-queue navigation.
    setupFetch()
    const wrapper = mount(DataUseContractsOverview, {
      props: { mode: 'my-requests', currentUser: user, routeQuery: 'search=Customer&page=3' },
    })
    await flushPromises()
    await wrapper.get('.duc-attention button').trigger('click')
    expect(wrapper.emitted('navigate')?.slice(-1)[0]).toEqual([
      'data-use-contracts?search=Customer&view=reviews',
    ])
  })
})
