import risk from './requestRisk.examples.json'
import { chooseSelectOption, dataProductPageFixture } from '../../testUtils'
import { enableAutoUnmount, flushPromises, mount } from '@vue/test-utils'
import { afterEach, describe, expect, it, vi } from 'vitest'
import RequestDataUseContractPage from './RequestDataUseContractPage.vue'

enableAutoUnmount(afterEach)

const useCase = {
  id: 12,
  name: 'Retention',
  description: 'Predict churn',
  domain_id: 1,
  type: 'offensive',
  status: 'active',
}
const activity = { id: 21, name: 'Validate information', description: 'Check input data' }
const product = {
  id: 4,
  name: 'Customer Master',
  definition: 'Customer records',
  domain_id: 1,
  type: 'subject-oriented',
  update_frequency: 'daily',
  status: 'published',
}
const currentUser = {
  id: 7,
  username: 'alex',
  firstname: 'Alex',
  lastname: 'Example',
  email: 'alex@example.test',
  is_disabled: false,
  roles_and_responsibilities: [],
  role: 'guest' as const,
}

// A metadata preview leaves the final contract response independently controllable.
const review = {
  fingerprint: 'a'.repeat(64),
  odcs_document: { schema: [] },
  bindings: [],
  policies: {
    target: 'source_system',
    columns: [
      {
        data_product_id: 4,
        table_asset_id: 41,
        column_asset_id: 411,
        action: 'include',
        reason: 'Requested by the consumer',
      },
    ],
  },
  masking_catalog: [],
}
function creationCalls(calls: [RequestInfo | URL, RequestInit?][]) {
  return calls.filter(
    ([url, init]) => String(url).endsWith('/data-use-contracts') && init?.method === 'POST',
  )
}

function setupFetch(postResponse?: () => Promise<Response>, preview: object = review) {
  const fetch = vi.fn((input: RequestInfo | URL, init?: RequestInit) => {
    const path = new URL(String(input), 'http://localhost').pathname
    if (path === '/api/data-use-contracts/request-scope')
      return Promise.resolve(Response.json(preview))
    if (init?.method === 'POST' && postResponse) return postResponse()
    const responses: Record<string, unknown> = {
      '/api/data-products/discovery': dataProductPageFixture([product]),
      '/api/data-products/4': product,
      '/api/domains': [{ id: 1, name: 'Customer' }],
      '/api/use-cases': { items: [useCase], total: 1 },
      '/api/use-cases/12': useCase,
      '/api/use-cases/12/activities': [activity],
      '/api/data-use-contracts/42': {
        id: 42,
        status: 'proposed',
        use_case_id: 12,
        use_case: useCase,
        use_case_activity: activity,
        use_case_activity_id: activity.id,
        updated_at: '2026-10-16T09:00:00',
        purpose: 'Canonical saved purpose',
        justification: 'Canonical saved justification',
        start_date: '2026-10-20',
        end_date: null,
        created_at: '2026-10-16T09:00:00',
        requested_by: {
          username: 'persisted-requester',
          firstname: 'Saved',
          lastname: 'Requester',
        },
        data_products: [],
        approval_summary: { total: 1, pending: 1, approved: 0, rejected: 0 },
      },
    }
    return Promise.resolve(Response.json(responses[path]))
  })
  vi.stubGlobal('fetch', fetch)
  return fetch
}

afterEach(() => {
  vi.useRealTimers()
  vi.unstubAllGlobals()
})

describe('RequestDataUseContractPage', () => {
  it.each(risk.cases)(
    'previews the submission risk for $name',
    async ({ product, policies, expected }) => {
      // Exercise the same effective decisions as the server through the real review step.
      setupFetch(undefined, {
        ...review,
        bindings: risk.bindings,
        bundles: risk.bundles,
        product_classifications: { 4: product },
        policies,
      })
      const wrapper = mount(RequestDataUseContractPage, {
        props: { currentUser, routeQuery: 'useCaseId=12&dataProductId=4' },
      })
      await flushPromises()
      if (wrapper.find('#duc-activity').exists())
        await chooseSelectOption(wrapper, 'duc-activity', activity.name)
      await wrapper.get('#duc-purpose').setValue('Predict churn')
      await wrapper.get('#duc-justification').setValue('Improve retention')
      await wrapper.get('#duc-start').setValue('2026-10-20')
      await wrapper.get('form').trigger('submit')
      await flushPromises()
      expect(wrapper.get('.duc-risk__badge').text().toLowerCase()).toBe(expected)
    },
  )

  it('matches the contract symbol to the request header accent', async () => {
    // The request keeps its contract identity while sharing the amber workflow palette.
    setupFetch()
    const wrapper = mount(RequestDataUseContractPage, { props: { currentUser, routeQuery: '' } })
    await flushPromises()
    const icon = wrapper.get('.entity-hero-icon')
    expect(icon.attributes('data-entity-icon')).toBe('scroll-text')
    expect(icon.attributes('style')).toContain('color: var(--entity-accent-color)')
  })

  it('uses the Domain tree to filter products without changing their selection', async () => {
    vi.useFakeTimers()
    // Searching the hierarchy changes discovery scope, not the contract's chosen products.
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
    const wrapper = mount(RequestDataUseContractPage, { props: { currentUser, routeQuery: '' } })
    await flushPromises()
    await wrapper.get('input[aria-label="Select Customer Master"]').setValue(true)
    await chooseSelectOption(wrapper, 'duc-domain', 'Belgium')
    await vi.advanceTimersByTimeAsync(250)
    const requests = fetch.mock.calls
      .map(([input]) => new URL(String(input), 'http://localhost'))
      .filter((url) => url.pathname === '/api/data-products/discovery')
    expect(requests.slice(-1)[0].searchParams.getAll('domain_ids')).toEqual(['11'])
    expect(
      wrapper.get<HTMLInputElement>('input[aria-label="Select Customer Master"]').element.checked,
    ).toBe(true)
    await chooseSelectOption(wrapper, 'duc-domain', 'All domains')
    await vi.advanceTimersByTimeAsync(250)
    const last = fetch.mock.calls
      .map(([input]) => new URL(String(input), 'http://localhost'))
      .filter((url) => url.pathname === '/api/data-products/discovery')
      .slice(-1)[0]
    expect(last.searchParams.has('domain_ids')).toBe(false)
  })

  it('shows server search matches underneath the search and selects the matching use case', async () => {
    vi.useFakeTimers()
    const fetch = setupFetch()
    const original = fetch.getMockImplementation()!
    const applicationCase = { ...useCase, id: 21, name: 'Application Portfolio Optimisation' }
    fetch.mockImplementation((input: RequestInfo | URL, init?: RequestInit) => {
      const url = new URL(String(input), 'http://localhost')
      if (url.pathname === '/api/use-cases' && url.searchParams.get('search') === 'appl')
        return Promise.resolve(Response.json({ items: [applicationCase], total: 1 }))
      return original(input, init)
    })
    const wrapper = mount(RequestDataUseContractPage, { props: { currentUser, routeQuery: '' } })
    await flushPromises()
    await wrapper.get('#duc-case-search').setValue('appl')
    expect(wrapper.text()).toContain('Searching use cases…')
    expect(wrapper.find('.duc-case-results').exists()).toBe(false)
    await vi.advanceTimersByTimeAsync(250)
    await flushPromises()
    expect(fetch).toHaveBeenCalledWith(
      '/api/use-cases?search=appl&sort=name-asc&offset=0&limit=20',
      expect.objectContaining({ method: 'GET' }),
    )
    expect(wrapper.get('.duc-case-results').text()).toContain('Application Portfolio Optimisation')
    expect(wrapper.find('#duc-case').exists()).toBe(false)
    await wrapper.get('.duc-case-option').trigger('click')
    expect(wrapper.get('.duc-selected-case').text()).toContain('Application Portfolio Optimisation')
    expect(wrapper.get('aside').text()).toContain('Application Portfolio Optimisation')
    await wrapper.get('[aria-label="Change use case"]').trigger('click')
    await wrapper.get('#duc-case-search').setValue('')
    await vi.advanceTimersByTimeAsync(250)
    await flushPromises()
    expect(wrapper.find('[role="combobox"][id="duc-case"]').exists()).toBe(true)
  })

  it('distinguishes no matches from a failed use-case search and supports retry', async () => {
    vi.useFakeTimers()
    const fetch = setupFetch()
    const original = fetch.getMockImplementation()!
    fetch.mockImplementation((input: RequestInfo | URL, init?: RequestInit) => {
      const url = new URL(String(input), 'http://localhost')
      if (url.pathname === '/api/use-cases' && url.searchParams.get('search')) {
        if (url.searchParams.get('search') === 'missing')
          return Promise.resolve(Response.json({ items: [], total: 0 }))
        return Promise.resolve(Response.json({ detail: 'Search unavailable' }, { status: 503 }))
      }
      return original(input, init)
    })
    const wrapper = mount(RequestDataUseContractPage, { props: { currentUser, routeQuery: '' } })
    await flushPromises()
    await wrapper.get('#duc-case-search').setValue('missing')
    await vi.advanceTimersByTimeAsync(250)
    await flushPromises()
    expect(wrapper.text()).toContain('No use cases match your search.')
    await wrapper.get('#duc-case-search').setValue('appl')
    await vi.advanceTimersByTimeAsync(250)
    await flushPromises()
    expect(wrapper.get('[role="alert"]').text()).toContain('Search unavailable')
    expect(wrapper.text()).not.toContain('No use cases match your search.')
    fetch.mockImplementation(original)
    await wrapper.get('[role="alert"] button').trigger('click')
    await flushPromises()
    expect(wrapper.get('.duc-case-results').text()).toContain('Retention')
  })

  it('pages product choices on the server without losing selected products', async () => {
    // Products selected on another page remain in the request summary and can be revisited.
    const fetch = setupFetch()
    const original = fetch.getMockImplementation()!
    const second = { ...product, id: 5, name: 'Policy Data' }
    fetch.mockImplementation((input: RequestInfo | URL, init?: RequestInit) => {
      const url = new URL(String(input), 'http://localhost')
      if (url.pathname === '/api/data-products/discovery') {
        const page = dataProductPageFixture(
          Number(url.searchParams.get('offset')) === 6 ? [second] : [product],
        )
        return Promise.resolve(Response.json({ ...page, total: 7, catalogue_total: 7 }))
      }
      return original(input, init)
    })
    const wrapper = mount(RequestDataUseContractPage, {
      props: { currentUser, routeQuery: 'useCaseId=12' },
    })
    await flushPromises()
    await wrapper.get('input[aria-label="Select Customer Master"]').setValue(true)
    await wrapper
      .findAll('button')
      .find((button) => button.text() === 'More products')!
      .trigger('click')
    await flushPromises()
    await wrapper.get('input[aria-label="Select Policy Data"]').setValue(true)
    expect(wrapper.get('aside').text()).toContain('Selected data products (2)')
    await wrapper
      .findAll('button')
      .find((button) => button.text() === 'Previous products')!
      .trigger('click')
    await flushPromises()
    expect(
      wrapper.get<HTMLInputElement>('input[aria-label="Select Customer Master"]').element.checked,
    ).toBe(true)
    const queries = fetch.mock.calls
      .map(([input]) => new URL(String(input), 'http://localhost'))
      .filter((url) => url.pathname === '/api/data-products/discovery')
    expect(queries.map((url) => url.searchParams.get('offset'))).toEqual(['0', '6', '0'])
    expect(queries.every((url) => url.searchParams.get('limit') === '6')).toBe(true)
  })

  it('restores saved details by ID without loading the form or submitting again', async () => {
    const fetch = setupFetch()
    const wrapper = mount(RequestDataUseContractPage, {
      props: { currentUser, routeQuery: 'contractId=42' },
    })
    await flushPromises()
    expect(wrapper.find('form').exists()).toBe(false)
    expect(wrapper.text()).toContain('Canonical saved purpose')
    expect(fetch).toHaveBeenCalledExactlyOnceWith(
      '/api/data-use-contracts/42',
      expect.objectContaining({ method: 'GET' }),
    )
    // Historical receipts still open canonical revision history without a saved scope.
    expect(wrapper.find('a[href="#data-use-contracts/42?section=data-contract"]').exists()).toBe(
      false,
    )
    await wrapper.get('a[href="#data-use-contracts/42?section=revisions"]').trigger('click')
    expect(wrapper.emitted('navigate')).toEqual([['data-use-contracts/42?section=revisions']])
  })
  it('requires a use case, products, nonblank purpose/justification and valid dates', async () => {
    const fetch = setupFetch()
    const wrapper = mount(RequestDataUseContractPage, { props: { currentUser, routeQuery: '' } })
    await flushPromises()
    await wrapper.get('form').trigger('submit')
    expect(wrapper.text()).toContain('Select one use case.')
    expect(wrapper.text()).toContain('Select at least one data product.')
    expect(wrapper.text()).toContain('Choose a start date.')
    await wrapper.setProps({ routeQuery: 'useCaseId=12&dataProductId=4' })
    await flushPromises()
    if (wrapper.find('#duc-activity').exists())
      await chooseSelectOption(wrapper, 'duc-activity', activity.name)
    await wrapper.get('#duc-purpose').setValue('   ')
    await wrapper.get('#duc-start').setValue('2026-10-20')
    await wrapper.get('#duc-end').setValue('2026-10-19')
    await wrapper.get('form').trigger('submit')
    expect(wrapper.text()).toContain('Describe how the data will be used.')
    expect(wrapper.text()).toContain('Explain why the data is needed.')
    expect(wrapper.text()).toContain('End date must not be before start date.')
    expect(fetch.mock.calls.some(([, init]) => init?.method === 'POST')).toBe(false)
  })

  it('preselects editable entities and prevents duplicate product selection', async () => {
    setupFetch()
    const wrapper = mount(RequestDataUseContractPage, {
      props: { currentUser, routeQuery: 'useCaseId=12&dataProductId=4' },
    })
    await flushPromises()
    expect(wrapper.get('.duc-selected-case').text()).toContain('Retention')
    // The Use Case heading must render its decorative glyph without unresolved-component warnings.
    expect(wrapper.find('.duc-section-heading svg').exists()).toBe(true)
    expect(
      wrapper.find('.duc-section-heading [data-entity-type="data_product"] svg').exists(),
    ).toBe(true)
    expect(wrapper.get<HTMLInputElement>('input[type="checkbox"]').element.checked).toBe(true)
    await wrapper.get('[aria-label="Remove Customer Master"]').trigger('click')
    expect(wrapper.get<HTMLInputElement>('input[type="checkbox"]').element.checked).toBe(false)
    await wrapper.get('input[type="checkbox"]').setValue(true)
    await wrapper.get('input[type="checkbox"]').setValue(false)
    await wrapper.get('input[type="checkbox"]').setValue(true)
    expect(wrapper.get('aside').text()).toContain('Selected data products (1)')
    await wrapper.get('[aria-label="Change use case"]').trigger('click')
    expect(wrapper.find('.duc-selected-case').exists()).toBe(false)
    expect(wrapper.find('[role="combobox"][id="duc-case"]').exists()).toBe(true)
  })

  it('sends only the create schema, blocks duplicate submissions and displays the saved contract', async () => {
    let resolvePost!: (response: Response) => void
    const fetch = setupFetch(
      () =>
        new Promise((resolve) => {
          resolvePost = resolve
        }),
    )
    const wrapper = mount(RequestDataUseContractPage, {
      props: { currentUser, routeQuery: 'useCaseId=12&dataProductId=4' },
    })
    await flushPromises()
    if (wrapper.find('#duc-activity').exists())
      await chooseSelectOption(wrapper, 'duc-activity', activity.name)
    await wrapper.get('#duc-purpose').setValue('  Predict churn  ')
    await wrapper.get('#duc-justification').setValue('Improve retention')
    await wrapper.get('#duc-start').setValue('2026-10-20')
    await wrapper.get('form').trigger('submit')
    await flushPromises()
    expect(wrapper.get('h1').text()).toBe('Review requested data')
    await wrapper.get('form').trigger('submit')
    await wrapper.get('form').trigger('submit')
    const posts = creationCalls(fetch.mock.calls)
    expect(posts).toHaveLength(1)
    expect(JSON.parse(String(posts[0]?.[1]?.body))).toEqual({
      use_case_activity_id: activity.id,
      data_product_ids: [4],
      purpose: 'Predict churn',
      justification: 'Improve retention',
      start_date: '2026-10-20',
      end_date: null,
      reviewed_scope: { fingerprint: review.fingerprint, policies: review.policies },
    })
    expect(wrapper.get('fieldset').attributes('disabled')).toBeDefined()
    expect(wrapper.get('#duc-domain').attributes('disabled')).toBeDefined()
    resolvePost(Response.json({ id: 42, status: 'proposed', use_case_id: 12, data_products: [] }))
    await flushPromises()
    expect(wrapper.get('h1').text()).toBe('DUC-0042')
    expect(wrapper.text()).toContain('Request submitted successfully')
    expect(wrapper.text()).toContain('DUC-0042')
    expect(wrapper.text()).toContain('Canonical saved purpose')
    expect(wrapper.text()).toContain('Saved Requester')
    expect(location.hash).toBe('#data-use-contracts/request?contractId=42')
    expect(
      fetch.mock.calls.filter(([url]) => String(url).endsWith('/data-use-contracts/42')),
    ).toHaveLength(1)
    await wrapper.get('a[href="#data-use-contracts/42?section=revisions"]').trigger('click')
    expect(wrapper.emitted('navigate')).toEqual([['data-use-contracts/42?section=revisions']])
  })

  it('surfaces API errors without losing the request and allows retry', async () => {
    const fetch = setupFetch(() =>
      Promise.resolve(Response.json({ detail: 'Product unavailable.' }, { status: 422 })),
    )
    const wrapper = mount(RequestDataUseContractPage, {
      props: { currentUser, routeQuery: 'useCaseId=12&dataProductId=4' },
    })
    await flushPromises()
    if (wrapper.find('#duc-activity').exists())
      await chooseSelectOption(wrapper, 'duc-activity', activity.name)
    await wrapper.get('#duc-purpose').setValue('Predict churn')
    await wrapper.get('#duc-justification').setValue('Improve retention')
    await wrapper.get('#duc-start').setValue('2026-10-20')
    await wrapper.get('form').trigger('submit')
    await flushPromises()
    expect(wrapper.get('h1').text()).toBe('Review requested data')
    await wrapper.get('form').trigger('submit')
    await flushPromises()
    expect(wrapper.get('[role="alert"]').text()).toBe('Product unavailable.')
    expect(wrapper.get<HTMLTextAreaElement>('#duc-purpose').element.value).toBe('Predict churn')
    expect(wrapper.get('button[type=submit]').attributes('disabled')).toBeUndefined()
    await wrapper.get('form').trigger('submit')
    await flushPromises()
    expect(creationCalls(fetch.mock.calls)).toHaveLength(2)
  })

  it('immediately explains submission, reassures after 10 seconds and resets after failure', async () => {
    vi.useFakeTimers()
    let resolvePost!: (response: Response) => void
    const fetch = setupFetch(
      () =>
        new Promise((resolve) => {
          resolvePost = resolve
        }),
    )
    const wrapper = mount(RequestDataUseContractPage, {
      attachTo: document.body,
      props: { currentUser, routeQuery: 'useCaseId=12&dataProductId=4' },
    })
    await flushPromises()
    if (wrapper.find('#duc-activity').exists())
      await chooseSelectOption(wrapper, 'duc-activity', activity.name)
    await wrapper.get('#duc-purpose').setValue('Predict churn')
    await wrapper.get('#duc-justification').setValue('Improve retention')
    await wrapper.get('#duc-start').setValue('2026-10-20')
    await wrapper.get('form').trigger('submit')
    await flushPromises()
    expect(wrapper.get('h1').text()).toBe('Review requested data')
    await wrapper.get('form').trigger('submit')
    await flushPromises()
    const notice = wrapper.get('.duc-submission-notice')
    expect(notice.text()).toContain('Submitting your request')
    expect(notice.text()).toContain('1 Data Product')
    expect(notice.element).toBe(document.activeElement)
    expect(notice.get('progress').attributes('value')).toBeUndefined()
    expect(notice.text()).not.toContain('Still waiting')
    expect(wrapper.text()).not.toContain('Request submitted successfully')
    await vi.advanceTimersByTimeAsync(9999)
    expect(notice.text()).not.toContain('Still waiting')
    await vi.advanceTimersByTimeAsync(1)
    expect(notice.text()).toContain('Still waiting for the server to finish.')
    await wrapper.get('form').trigger('submit')
    expect(creationCalls(fetch.mock.calls)).toHaveLength(1)
    resolvePost(Response.json({ detail: 'Product unavailable.' }, { status: 422 }))
    await flushPromises()
    expect(wrapper.find('.duc-submission-notice').exists()).toBe(false)
    expect(wrapper.get('[role="alert"]').text()).toBe('Product unavailable.')
    await wrapper.get('form').trigger('submit')
    await flushPromises()
    expect(wrapper.get('.duc-submission-notice').text()).not.toContain('Still waiting')
    resolvePost(Response.json({ id: 42, status: 'proposed', use_case_id: 12, data_products: [] }))
    await flushPromises()
    expect(wrapper.find('.duc-submission-notice').exists()).toBe(false)
    await vi.advanceTimersByTimeAsync(10000)
    expect(wrapper.find('.duc-submission-notice').exists()).toBe(false)
    expect(wrapper.text()).toContain('Request submitted successfully')
  })

  it('reports invalid preselection instead of silently ignoring it', async () => {
    const fetch = setupFetch()
    const wrapper = mount(RequestDataUseContractPage, {
      props: { currentUser, routeQuery: 'useCaseId=invalid' },
    })
    await flushPromises()
    expect(wrapper.get('[role="alert"]').text()).toContain('Invalid useCaseId')
    expect(fetch).not.toHaveBeenCalled()
  })

  it('ignores stale preselection responses after a route change', async () => {
    const fetch = setupFetch()
    let resolveProduct!: (response: Response) => void
    fetch.mockImplementationOnce(
      () =>
        new Promise((resolve) => {
          resolveProduct = resolve
        }),
    )
    const wrapper = mount(RequestDataUseContractPage, {
      props: { currentUser, routeQuery: 'dataProductId=4' },
    })
    await wrapper.setProps({ routeQuery: 'useCaseId=12' })
    await flushPromises()
    expect(wrapper.get('.duc-selected-case').text()).toContain('Retention')
    resolveProduct(Response.json([product]))
    await flushPromises()
    expect(wrapper.get('aside').text()).toContain('Selected data products (0)')
    expect(wrapper.get('.duc-selected-case').text()).toContain('Retention')
  })

  it('resets the form on route changes and ignores a previous submission response', async () => {
    let resolvePost!: (response: Response) => void
    setupFetch(
      () =>
        new Promise((resolve) => {
          resolvePost = resolve
        }),
    )
    const wrapper = mount(RequestDataUseContractPage, {
      props: { currentUser, routeQuery: 'useCaseId=12&dataProductId=4' },
    })
    await flushPromises()
    if (wrapper.find('#duc-activity').exists())
      await chooseSelectOption(wrapper, 'duc-activity', activity.name)
    await wrapper.get('#duc-purpose').setValue('Predict churn')
    await wrapper.get('#duc-justification').setValue('Improve retention')
    await wrapper.get('#duc-start').setValue('2026-10-20')
    await wrapper.get('form').trigger('submit')
    await flushPromises()
    expect(wrapper.get('h1').text()).toBe('Review requested data')
    await wrapper.get('form').trigger('submit')
    await wrapper.setProps({ routeQuery: 'useCaseId=12' })
    await flushPromises()
    resolvePost(Response.json({ id: 42, status: 'proposed', use_case_id: 12, data_products: [] }))
    await flushPromises()
    expect(wrapper.get('h1').text()).toBe('Request data use contract')
    expect(wrapper.get<HTMLTextAreaElement>('#duc-purpose').element.value).toBe('')
    expect(wrapper.get('aside').text()).toContain('Selected data products (0)')
    expect(wrapper.get('fieldset').attributes('disabled')).toBeUndefined()
  })
})
