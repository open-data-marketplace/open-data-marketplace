import { enableAutoUnmount, flushPromises, mount } from '@vue/test-utils'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { onSignInRequested, setAnonymousVisitor } from '../../services/accessState'
import type { User } from '../../services/auth'
import type { DataUseContractOverviewItem } from '../../services/dataUseContracts'
import type { UseCaseContractDataProductPage, UseCaseDetailResponse } from '../../services/useCases'
import UseCaseConsumerDetail from './UseCaseConsumerDetail.vue'
import UseCaseDataUseContracts from './UseCaseDataUseContracts.vue'
import UseCaseContractDataProducts from './UseCaseContractDataProducts.vue'
import ReportIssueDialog from '../data_issues/ReportIssueDialog.vue'

beforeEach(() => {
  // Each scenario starts as a signed-in reader unless it explicitly exercises public browsing.
  setAnonymousVisitor(false)
  window.history.replaceState(null, '', '/#use-cases/42')
})
enableAutoUnmount(afterEach)
const user: User = {
  id: 7,
  username: 'laura',
  firstname: 'Laura',
  lastname: 'de Vries',
  email: 'laura@example.test',
  role: 'admin',
  is_disabled: false,
  roles_and_responsibilities: [],
}
const domain = {
  id: 2,
  name: 'IT',
  description: 'Information Technology',
  functional_owner_id: 7,
  icon: 'database',
}
const useCase: UseCaseDetailResponse = {
  id: 42,
  name: 'Application Portfolio Optimisation',
  description: 'Understand the application landscape.',
  business_objective: 'Simplify the application landscape.',
  type: 'defensive',
  status: 'active',
  domain_id: 2,
  use_case_owner_id: 7,
  created_at: '2026-01-01T10:00:00',
  updated_at: '2026-10-16T10:00:00',
  domain,
  owner: user,
  business_terms: [
    {
      id: 10,
      name: 'Application',
      definition: 'A software application',
      glossary_id: 1,
      status: 'published',
    },
  ],
}
const contract: DataUseContractOverviewItem = {
  id: 12,
  reference: 'DUC-0012',
  purpose: 'Analyse application usage and rationalisation opportunities',
  status: 'proposed',
  use_case_activity: { id: 21, name: 'Validate information', description: 'Check input data' },
  use_case: useCase,
  data_products: [
    {
      id: 4,
      name: 'Application Inventory',
      description: 'Application catalogue information.',
      domain,
      asset_overview: [],
    },
    {
      id: 5,
      name: 'Cost Data',
      description: 'Application cost information.',
      domain,
      asset_overview: [],
    },
    {
      id: 6,
      name: 'Vulnerability Data',
      description: 'Application vulnerability information.',
      domain,
      asset_overview: [],
    },
  ],
  submitted_by: { id: 7, display_name: 'Laura de Vries' },
  submitted_at: '2026-03-12T10:24:00Z',
  start_date: '2026-04-01',
  end_date: null,
  approval_summary: { total: 3, pending: 3, approved: 0, rejected: 0 },
  pending_reviews: [],
}
const products: UseCaseContractDataProductPage = {
  items: [
    {
      id: 4,
      family_id: 4,
      major_version: 1,
      publication_method: 'steward_ui',
      name: 'Application Inventory',
      definition: 'Applications',
      type: 'subject-oriented',
      update_frequency: 'daily',
      status: 'published',
      icon: 'database',
      certification_status: true,
      // Published product responses include the owner's accepted responsibility.
      ownership_acknowledged: true,
      last_updated: '2026-10-16T10:00:00',
      domain_id: 2,
      data_product_owner_id: 7,
      domain,
      owner: user,
      contract_count: 2,
    },
  ],
  total: 1,
}
function setup(
  options: {
    empty?: boolean
    contractsFailed?: boolean
    productsFailed?: boolean
    detailFailed?: boolean
    total?: number
  } = {},
) {
  const fetch = vi.fn((input: RequestInfo | URL) => {
    const url = new URL(String(input), 'http://localhost')
    if (/\/use-cases\/\d+$/.test(url.pathname))
      return Promise.resolve(
        options.detailFailed
          ? Response.json({ detail: 'Use case unavailable.' }, { status: 503 })
          : Response.json({ ...useCase, id: Number(url.pathname.split('/').pop()) }),
      )
    if (url.pathname === '/api/data-use-contracts')
      return Promise.resolve(
        options.contractsFailed
          ? Response.json({ detail: 'Contract read failed.' }, { status: 503 })
          : Response.json({
              items: options.empty
                ? []
                : [
                    {
                      ...contract,
                      use_case: { ...useCase, id: Number(url.searchParams.get('use_case_id')) },
                    },
                  ],
              total: options.empty ? 0 : (options.total ?? 1),
              page: Number(url.searchParams.get('page')),
              page_size: 5,
              total_pages: 1,
            }),
      )
    if (url.pathname.endsWith('/business-values')) return Promise.resolve(Response.json([]))
    if (url.pathname.endsWith('/contract-data-products'))
      return Promise.resolve(
        options.productsFailed
          ? Response.json({ detail: 'Product read failed.' }, { status: 503 })
          : Response.json(options.empty ? { items: [], total: 0 } : products),
      )
    throw new Error(`Unexpected request: ${url}`)
  })
  vi.stubGlobal('fetch', fetch)
  return fetch
}
afterEach(() => {
  setAnonymousVisitor(false)
  vi.unstubAllGlobals()
  vi.restoreAllMocks()
})

describe('Use Case governed detail', () => {
  it('offers anonymous readers contextual sign-in without requesting protected contracts', async () => {
    // Public browsing explains access without turning an expected state into an error alert.
    const fetch = setup()
    setAnonymousVisitor(true)
    const signIn = vi.fn()
    const unsubscribe = onSignInRequested(signIn)
    try {
      const wrapper = mount(UseCaseDataUseContracts, { props: { useCaseId: 42, isAdmin: false } })
      await flushPromises()
      expect(fetch).not.toHaveBeenCalled()
      expect(wrapper.find('[role="alert"]').exists()).toBe(false)
      expect(wrapper.find('[role="status"]').exists()).toBe(false)
      expect(wrapper.text()).toContain('to view data use contracts for this use case')
      await wrapper.get('button').trigger('click')
      expect(signIn).toHaveBeenCalledWith('use-cases/42')

      // A sign-in transition loads contracts, and sign-out clears their private presentation.
      setAnonymousVisitor(false)
      await flushPromises()
      expect(fetch).toHaveBeenCalledTimes(1)
      expect(wrapper.text()).toContain('DUC-0012')
      setAnonymousVisitor(true)
      await flushPromises()
      expect(fetch).toHaveBeenCalledTimes(1)
      expect(wrapper.text()).not.toContain('DUC-0012')
      expect(wrapper.get('button').text()).toBe('Sign in')
    } finally {
      unsubscribe()
    }
  })

  it('shows only the selected relationship section and restores the full overview without refetching', async () => {
    const fetch = setup()
    const wrapper = mount(UseCaseConsumerDetail, {
      props: { useCaseId: 42, currentUser: user },
      attachTo: document.body,
      global: { stubs: { DataExplorer: true } },
    })
    await flushPromises()
    const tabs = wrapper.findAll('[role="tab"]')
    const keyInformation = wrapper.get('[aria-labelledby="uc-overview-heading"]')
    const contracts = wrapper.getComponent(UseCaseDataUseContracts)
    const dataProducts = wrapper.getComponent(UseCaseContractDataProducts)
    await tabs[2].trigger('click')
    expect(tabs[2].attributes('aria-selected')).toBe('true')
    expect(wrapper.get('[role="tabpanel"]').attributes('aria-labelledby')).toBe(
      tabs[2].attributes('id'),
    )
    expect(contracts.isVisible()).toBe(true)
    expect(dataProducts.isVisible()).toBe(false)
    expect(keyInformation.isVisible()).toBe(false)
    expect(wrapper.get('aside').isVisible()).toBe(false)
    expect(wrapper.get('h1').isVisible()).toBe(true)
    await tabs[3].trigger('click')
    expect(contracts.isVisible()).toBe(false)
    expect(dataProducts.isVisible()).toBe(true)
    expect(keyInformation.isVisible()).toBe(false)
    expect(wrapper.get('aside').isVisible()).toBe(false)
    await tabs[0].trigger('click')
    expect(keyInformation.isVisible()).toBe(true)
    expect(contracts.isVisible()).toBe(true)
    expect(dataProducts.isVisible()).toBe(true)
    expect(wrapper.get('aside').isVisible()).toBe(true)
    expect(fetch).toHaveBeenCalledTimes(5)
  })

  it('supports keyboard tab selection and resets to overview for another Use Case', async () => {
    setup()
    const wrapper = mount(UseCaseConsumerDetail, {
      props: { useCaseId: 42, currentUser: user },
      attachTo: document.body,
    })
    await flushPromises()
    const tabs = wrapper.findAll('[role="tab"]')
    for (const [index, key, selected] of [
      [0, 'ArrowRight', 1],
      [1, 'End', 4],
      [4, 'ArrowRight', 0],
      [0, 'ArrowLeft', 4],
      [4, 'Home', 0],
    ] as const) {
      await tabs[index].trigger('keydown', { key })
      expect(tabs[selected].attributes('aria-selected')).toBe('true')
      expect(tabs[selected].attributes('tabindex')).toBe('0')
      expect(document.activeElement).toBe(tabs[selected].element)
    }
    await tabs[1].trigger('click')
    await wrapper.setProps({ useCaseId: 43 })
    await flushPromises()
    expect(wrapper.get('[role="tab"][aria-selected="true"]').text()).toBe('Overview')
    expect(wrapper.get('[aria-labelledby="uc-overview-heading"]').isVisible()).toBe(true)
  })

  it('loads key information, contracts and server-aggregated products with five bounded requests including the driver catalogue', async () => {
    const fetch = setup()
    const wrapper = mount(UseCaseConsumerDetail, { props: { useCaseId: 42, currentUser: user } })
    await flushPromises()
    expect(wrapper.get('h1').text()).toBe(useCase.name)
    // Use Case identity and actions stay together in the shared full-width detail shell.
    const hero = wrapper.get('.entity-hero--bleed')
    expect(hero.attributes('data-hero-family')).toBe('use-case')
    expect(hero.attributes('data-hero-size')).toBe('compact')
    expect(hero.attributes('data-entity-emphasis')).toBe('detail')
    expect(hero.find('.app-breadcrumb--overlay').exists()).toBe(true)
    expect(hero.text()).toContain(useCase.description)
    expect(hero.find('.use-case-detail__tags').exists()).toBe(true)
    expect(hero.find('.use-case-detail__actions').exists()).toBe(true)
    expect(hero.find('.use-case-detail__updated').exists()).toBe(true)
    expect(wrapper.classes()).not.toContain('container')
    for (const text of [
      'Key information',
      useCase.description,
      useCase.business_objective,
      'Data use contracts (1)',
      'Data products (1)',
    ])
      expect(wrapper.text()).toContain(text)
    const tables = wrapper.findAll('table')
    expect(tables).toHaveLength(2)
    expect(tables[0]?.text()).toContain('DUC-0012')
    expect(tables[0]?.text()).toContain(contract.purpose)
    expect(tables[0]?.text()).toContain('Pending')
    expect(wrapper.get('[aria-label="Other data products: Vulnerability Data"]').text()).toBe('+1')
    expect(wrapper.findAll('.uc-product-table tbody tr')).toHaveLength(1)
    expect(wrapper.get('.uc-product-table tbody td:last-child').text()).toBe('2')
    expect(wrapper.get('a[href="#products/4"]').text()).toBe('Application Inventory')
    expect(wrapper.get('a[href="#business-terms/10"]').text()).toBe('Application')
    expect(wrapper.get('a[href="#data-use-contracts/12"]').text()).toBe('DUC-0012')
    expect(wrapper.findAll('button').some((button) => button.text() === 'View')).toBe(false)
    expect(wrapper.text()).not.toMatch(
      /Documents|Recent activity|Target end date|Start date.*Key information/,
    )
    expect(fetch).toHaveBeenCalledTimes(5)
    const listUrl = new URL(String(fetch.mock.calls[1]?.[0]), 'http://localhost')
    expect(listUrl.searchParams.get('use_case_id')).toBe('42')
    expect(listUrl.searchParams.get('page_size')).toBe('5')
    expect(listUrl.searchParams.has('requested_by_me')).toBe(false)
  })

  it('preserves request navigation with the current Use Case preselected', async () => {
    setup()
    const wrapper = mount(UseCaseConsumerDetail, { props: { useCaseId: 42, currentUser: user } })
    await flushPromises()
    await wrapper.get('.use-case-detail__actions .actions-trigger').trigger('click')
    await wrapper.get('.use-case-detail__actions [role="menuitem"]').trigger('click')
    expect(wrapper.emitted('navigate')).toEqual([['data-use-contracts/request?useCaseId=42']])
  })

  it('reports the current Use Case through its Data Domain only for enabled members', async () => {
    // A concern starts against the Use Case identity without changing contract creation.
    setup()
    const wrapper = mount(UseCaseConsumerDetail, { props: { useCaseId: 42, currentUser: user } })
    await flushPromises()
    await wrapper.get('.actions-trigger').trigger('click')
    expect(wrapper.get('[data-testid="report-use-case-issue"]').text()).toBe('Report an issue')
    await wrapper.get('[data-testid="report-use-case-issue"]').trigger('click')
    const dialog = wrapper.getComponent(ReportIssueDialog)
    expect(dialog.props('subject')).toEqual({
      subject_type: 'use_case',
      subject_id: 42,
      role: 'PRIMARY',
    })
    expect(dialog.props('domainId')).toBe(2)
    expect(dialog.props('candidateProductId')).toBeUndefined()
    await dialog.vm.$emit('close')
    await wrapper.setProps({ currentUser: { ...user, is_disabled: true } })
    await flushPromises()
    await wrapper.get('.actions-trigger').trigger('click')
    expect(wrapper.find('[data-testid="report-use-case-issue"]').exists()).toBe(false)
  })

  it('shows purposeful empty sections and never substitutes legacy direct product links', async () => {
    setup({ empty: true })
    const wrapper = mount(UseCaseConsumerDetail, { props: { useCaseId: 42, currentUser: user } })
    await flushPromises()
    expect(wrapper.text()).toContain('No data use contracts yet')
    expect(wrapper.text()).toContain('No data products through contracts yet')
    expect(wrapper.find('table').exists()).toBe(false)
    expect(
      wrapper.findAll('button').filter((button) => button.text() === 'Create Data Use Contract'),
    ).toHaveLength(1)
  })

  it('keeps the hero and independent sections visible during related failures and retries', async () => {
    const options = { contractsFailed: true, productsFailed: true }
    setup(options)
    const wrapper = mount(UseCaseConsumerDetail, { props: { useCaseId: 42, currentUser: user } })
    await flushPromises()
    expect(wrapper.get('h1').text()).toBe(useCase.name)
    expect(wrapper.findAll('[role="alert"]')).toHaveLength(2)
    expect(wrapper.text()).not.toContain('No data use contracts yet')
    options.contractsFailed = false
    options.productsFailed = false
    await wrapper
      .getComponent(UseCaseDataUseContracts)
      .get('.uc-inline-state button')
      .trigger('click')
    await wrapper
      .getComponent(UseCaseContractDataProducts)
      .get('.uc-inline-state button')
      .trigger('click')
    await flushPromises()
    expect(wrapper.find('[role="alert"]').exists()).toBe(false)
    expect(wrapper.findAll('table')).toHaveLength(2)
  })

  it('retries detail failures without making relationship calls prematurely', async () => {
    const options = { detailFailed: true }
    const fetch = setup(options)
    const wrapper = mount(UseCaseConsumerDetail, { props: { useCaseId: 42, currentUser: user } })
    await flushPromises()
    expect(fetch).toHaveBeenCalledTimes(1)
    expect(wrapper.get('[role="alert"]').text()).toContain('Use case unavailable')
    options.detailFailed = false
    await wrapper.get('.uc-inline-state button').trigger('click')
    await flushPromises()
    expect(wrapper.findAll('table')).toHaveLength(2)
  })

  it('uses server pagination and exposes filtered View all to guests', async () => {
    const fetch = setup({ total: 8 })
    const wrapper = mount(UseCaseDataUseContracts, { props: { useCaseId: 42, isAdmin: false } })
    await flushPromises()
    expect(wrapper.get('a[href="#data-use-contracts?use_case_id=42"]').text()).toContain('View all')
    const next = wrapper
      .findAll('.metadata-pagination button')
      .find((button) => button.text() === 'Next')
    await next?.trigger('click')
    await flushPromises()
    expect(
      new URL(String(fetch.mock.calls.slice(-1)[0]?.[0]), 'http://localhost').searchParams.get(
        'page',
      ),
    ).toBe('2')
    await wrapper.setProps({ isAdmin: false })
    expect(wrapper.find('a[href^="#admin"]').exists()).toBe(false)
  })

  it('ignores late data from a previous Use Case', async () => {
    let resolve!: (response: Response) => void
    const deferred = new Promise<Response>((done) => {
      resolve = done
    })
    const fetch = vi.fn((input: RequestInfo | URL) =>
      String(input).includes('use_case_id=42')
        ? deferred
        : Promise.resolve(
            Response.json({ items: [], total: 0, page: 1, page_size: 5, total_pages: 0 }),
          ),
    )
    vi.stubGlobal('fetch', fetch)
    const wrapper = mount(UseCaseDataUseContracts, { props: { useCaseId: 42, isAdmin: false } })
    await wrapper.setProps({ useCaseId: 43 })
    await flushPromises()
    resolve(Response.json({ items: [contract], total: 1, page: 1, page_size: 5, total_pages: 1 }))
    await flushPromises()
    expect(wrapper.text()).toContain('No data use contracts yet')
    expect(wrapper.text()).not.toContain('DUC-0012')
  })
})

it('places Explorer after Data products and follows its deep-link tab state', async () => {
  // Opening the graph leaves one inspector and preserves the original Use Case shell.
  const fetch = setup()
  const wrapper = mount(UseCaseConsumerDetail, {
    props: { useCaseId: 42, currentUser: user, routeQuery: '' },
    global: {
      stubs: {
        DataExplorer: {
          name: 'DataExplorer',
          props: ['rootId', 'adapter'],
          template: '<div data-use-case-explorer>{{ rootId }}</div>',
        },
      },
    },
  })
  await flushPromises()
  expect(
    wrapper
      .findAll('[role="tab"]')
      .map((tab) => tab.text())
      .slice(-2),
  ).toEqual(['Data products', 'Data Explorer'])
  expect(wrapper.find('[data-use-case-explorer]').exists()).toBe(false)
  expect(fetch.mock.calls.some(([url]) => String(url).includes('/explorer'))).toBe(false)
  await wrapper.get('#uc-explorer-heading-tab').trigger('click')
  await flushPromises()
  expect(wrapper.get('[data-use-case-explorer]').text()).toBe('42')
  expect(location.hash).toBe('#use-cases/42?tab=explorer')
  expect(wrapper.find('.use-case-detail__side').exists()).toBe(false)
  await wrapper.setProps({ routeQuery: 'tab=explorer' })
  await wrapper.setProps({ routeQuery: '' })
  expect(wrapper.get('#uc-overview-heading-tab').attributes('aria-selected')).toBe('true')
  await wrapper.setProps({ routeQuery: 'tab=explorer' })
  expect(wrapper.get('#uc-explorer-heading-tab').attributes('aria-selected')).toBe('true')
})

it.each(['activities', 'explorer'])(
  'lets anonymous readers open and deep-link to %s',
  async (tab) => {
    // Public browsing supports both tab navigation and shared links without requesting sign-in.
    setup()
    setAnonymousVisitor(true)
    const signIn = vi.fn()
    const unsubscribe = onSignInRequested(signIn)
    try {
      const wrapper = mount(UseCaseConsumerDetail, {
        props: { useCaseId: 42, routeQuery: '' },
        global: { stubs: { UseCaseActivities: true, DataExplorer: true } },
      })
      await flushPromises()
      await wrapper.get(`#uc-${tab}-heading-tab`).trigger('click')
      await flushPromises()
      expect(signIn).not.toHaveBeenCalled()
      expect(location.hash).toBe(`#use-cases/42?tab=${tab}`)
      expect(wrapper.get(`#uc-${tab}-heading-panel`).isVisible()).toBe(true)
      await wrapper.setProps({ routeQuery: '' })
      await wrapper.setProps({ routeQuery: `tab=${tab}` })
      expect(wrapper.get(`#uc-${tab}-heading-tab`).attributes('aria-selected')).toBe('true')
    } finally {
      unsubscribe()
    }
  },
)
