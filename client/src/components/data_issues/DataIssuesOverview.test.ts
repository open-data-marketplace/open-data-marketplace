import { enableAutoUnmount, flushPromises, mount } from '@vue/test-utils'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import DataIssuesOverview from './DataIssuesOverview.vue'
import FilterDropdown from '../shared/FilterDropdown.vue'
import { Info, Network } from '@lucide/vue'
import type { IssuePage } from '../../services/generated/issue_page'
import type { IssueListItem } from '../../services/generated/issue_list_item'
import { listDomains } from '../../services/domains'

vi.mock('../../services/domains', () => ({ listDomains: vi.fn() }))

const { getIssues, getIssueSummary, getIssueFilterOptions, downloadIssues } = vi.hoisted(() => ({
  getIssues: vi.fn(),
  getIssueSummary: vi.fn(),
  getIssueFilterOptions: vi.fn(),
  downloadIssues: vi.fn(),
}))
vi.mock('../../services/dataIssues', () => ({
  getIssues,
  getIssueSummary,
  getIssueFilterOptions,
  downloadIssues,
}))
enableAutoUnmount(afterEach)

const issue: IssueListItem = {
  id: 1,
  reference: 'DI-1',
  title: 'Missing customer data',
  category: 'COVERAGE',
  status: 'NEW',
  closure_outcome: null,
  severity: 'high',
  priority: 'high',
  owner: null,
  data_domain: { id: 2, name: 'Customer' },
  primary_subject: null,
  target_at: null,
  created_at: '2026-10-31T00:00:00Z',
  updated_at: '2026-10-31T00:00:00Z',
  blocked: false,
  overdue: false,
  version: 1,
  allowed_actions: [],
}
const page = (items: IssueListItem[]): IssuePage => ({
  items,
  total: items.length,
  offset: 0,
  limit: 25,
})

beforeEach(() => {
  vi.clearAllMocks()
  vi.mocked(listDomains).mockReset().mockResolvedValue([])
  getIssueFilterOptions.mockResolvedValue({ domains: [], owners: [] })
  getIssueSummary.mockResolvedValue({
    total: 1,
    by_status: { NEW: 1 },
    by_closure_outcome: {},
    blocked: 0,
    overdue: 0,
    unassigned: 1,
    awaiting_verification: 0,
  })
  getIssues.mockResolvedValue(page([issue]))
})

function mockDomainTree() {
  getIssueFilterOptions.mockResolvedValue({
    domains: [
      { id: 11, name: 'Belgium' },
      { id: 12, name: 'Czechia' },
    ],
    owners: [],
  })
  vi.mocked(listDomains).mockResolvedValue([
    { id: 10, name: 'International', description: '', functional_owner_id: 1, icon: null },
    {
      id: 11,
      name: 'Belgium',
      parent_domain_id: 10,
      description: '',
      functional_owner_id: 1,
      icon: null,
    },
    {
      id: 12,
      name: 'Czechia',
      parent_domain_id: 10,
      description: '',
      functional_owner_id: 1,
      icon: null,
    },
    {
      id: 13,
      name: 'Greece',
      parent_domain_id: 10,
      description: '',
      functional_owner_id: 1,
      icon: null,
    },
    { id: 20, name: 'Unrelated', description: '', functional_owner_id: 1, icon: null },
  ])
}

describe('shared Domain tree filter', () => {
  it('uses only visible issue domains plus ancestors and immediately filters lists and summaries', async () => {
    mockDomainTree()
    const wrapper = mount(DataIssuesOverview)
    await flushPromises()
    await wrapper.get('#issues-domains-trigger').trigger('click')
    await flushPromises()
    const panel = document.getElementById('issues-domains-panel')!
    expect(panel.querySelectorAll('input[type="checkbox"]')).toHaveLength(1)
    expect(panel.querySelector('.filter-dropdown__footer .button')).toBeNull()
    expect(wrapper.emitted('navigate')).toBeUndefined()
    panel.querySelector<HTMLButtonElement>('[aria-label="Expand International"]')!.click()
    await flushPromises()
    expect(wrapper.emitted('navigate')).toBeUndefined()
    expect(panel.querySelectorAll('input[type="checkbox"]')).toHaveLength(3)
    expect(panel.textContent).not.toContain('Greece')
    expect(panel.textContent).not.toContain('Unrelated')
    panel.querySelector<HTMLInputElement>('input[value="10"]')!.click()
    await flushPromises()
    expect(wrapper.emitted('navigate')).toEqual([['data-issues?domain=10&domain=11&domain=12']])
    getIssueSummary.mockClear()
    await wrapper.setProps({ routeQuery: 'domain=10&domain=11&domain=12' })
    await flushPromises()
    expect(getIssues).toHaveBeenLastCalledWith(
      expect.objectContaining({ data_domain_ids: [10, 11, 12], offset: 0 }),
    )
    expect(
      getIssueSummary.mock.calls.every(
        ([query]) => JSON.stringify(query.data_domain_ids) === '[10,11,12]',
      ),
    ).toBe(true)
    panel.querySelector<HTMLInputElement>('input[value="11"]')!.click()
    await flushPromises()
    expect(panel.querySelector<HTMLInputElement>('input[value="10"]')!.indeterminate).toBe(true)
    expect(wrapper.emitted('navigate')?.slice(-1)).toEqual([['data-issues?domain=12']])
    expect(listDomains).toHaveBeenCalledTimes(1)
  })

  it('restores URL selections without applying on open or search and clears immediately', async () => {
    mockDomainTree()
    const wrapper = mount(DataIssuesOverview, { props: { routeQuery: 'domain=11&domain=12' } })
    await flushPromises()
    await wrapper.get('#issues-domains-trigger').trigger('click')
    await flushPromises()
    const panel = document.getElementById('issues-domains-panel')!
    expect(wrapper.emitted('navigate')).toBeUndefined()
    expect(getIssues).toHaveBeenCalledTimes(1)
    const search = panel.querySelector<HTMLInputElement>('input[type="search"]')!
    search.value = 'Belgium'
    search.dispatchEvent(new Event('input'))
    await flushPromises()
    expect([...panel.querySelectorAll('li label')].map((label) => label.textContent)).toEqual([
      'International',
      'Belgium',
    ])
    expect(panel.querySelector<HTMLInputElement>('input[value="11"]')!.checked).toBe(true)
    expect(wrapper.emitted('navigate')).toBeUndefined()
    panel.querySelector<HTMLButtonElement>('.filter-dropdown__footer .text-link')!.click()
    await flushPromises()
    expect(wrapper.emitted('navigate')).toEqual([['data-issues']])
    await wrapper.setProps({ routeQuery: '' })
    await flushPromises()
    expect(getIssues).toHaveBeenLastCalledWith(expect.objectContaining({ data_domain_ids: [] }))
  })

  it.each(['hierarchy', 'facets'])(
    'surfaces and retries %s failures without losing issue results',
    async (failure) => {
      mockDomainTree()
      if (failure === 'hierarchy')
        vi.mocked(listDomains).mockRejectedValueOnce(new Error('Unavailable'))
      else getIssueFilterOptions.mockRejectedValueOnce(new Error('Unavailable'))
      const wrapper = mount(DataIssuesOverview)
      await flushPromises()
      expect(wrapper.text()).toContain(issue.title)
      expect(wrapper.get('.issues-filters [role="alert"]').text()).toContain(
        'Issue filter options could not be loaded.',
      )
      expect(wrapper.get('#issues-domains-trigger').attributes('disabled')).toBeDefined()
      await wrapper.get('.issues-filters [role="alert"] button').trigger('click')
      await flushPromises()
      expect(wrapper.find('.issues-filters [role="alert"]').exists()).toBe(false)
      expect(wrapper.get('#issues-domains-trigger').attributes('disabled')).toBeUndefined()
      expect(listDomains).toHaveBeenCalledTimes(2)
    },
  )
})

describe('overview header', () => {
  it.each<{
    props: Partial<InstanceType<typeof DataIssuesOverview>['$props']>
    heading: string
  }>([
    { props: { domainId: 2, domainName: 'Customer' }, heading: 'Open issues · Customer' },
    { props: { ownerId: 40 }, heading: 'Assigned issues' },
    { props: { reportedOnly: true }, heading: 'My issues' },
    {
      props: { reporterId: 40, reporterName: 'Alex Owner' },
      heading: 'Data issues · Reported by Alex Owner',
    },
  ])('retains locked scope in the heading: $heading', async ({ props, heading }) => {
    // Reused domain, task and user views retain their scope after the separate strip is removed.
    const wrapper = mount(DataIssuesOverview, { props })
    await flushPromises()
    expect(wrapper.get('#issues-list-heading').text()).toBe(`${heading} (1)`)
    expect(listDomains).not.toHaveBeenCalled()
  })

  it.each([
    ['', 'Open issues'],
    ['view=assigned', 'Assigned issues'],
    ['view=reported', 'Reported issues'],
    ['view=closed', 'Closed issues'],
    ['tile=overdue', 'Open issues · Overdue'],
    ['tile=unassigned', 'Open issues · Unassigned'],
    ['tile=verification', 'Open issues · Awaiting verification'],
    ['domain=2', 'Open issues · Customer'],
    ['domain=2&domain=3', 'Open issues · 2 data domains'],
    ['severity=high&q=missing', 'Open issues · Filtered'],
    ['view=assigned&overdue=1&domain=2', 'Assigned issues · Overdue · Customer'],
  ])('describes the issue scope in the list heading for %s', async (routeQuery, heading) => {
    // Selected views and narrowing filters remain visible without the redundant scope strip.
    getIssueFilterOptions.mockResolvedValue({ domains: [{ id: 2, name: 'Customer' }], owners: [] })
    const wrapper = mount(DataIssuesOverview, { props: { routeQuery } })
    await flushPromises()
    expect(wrapper.find('.issues-scope').exists()).toBe(false)
    expect(wrapper.get('#issues-list-heading').text()).toBe(`${heading} (1)`)
  })

  it('keeps counted issue views and route selection in the shared page navigation', async () => {
    const wrapper = mount(DataIssuesOverview)
    await flushPromises()
    const views = wrapper.get('nav[aria-label="Issue views"]')
    expect(views.classes()).toContain('marketplace-page-navigation')
    expect(views.attributes('data-navigation-scope')).toBe('page')
    expect(views.findAll('a').map((link) => link.text().replace(/\s+/g, ' '))).toEqual([
      'All open 1',
      'Assigned to me 1',
      'Reported by me 1',
      'Closed 1',
    ])
    const assigned = views.get('a[href="#data-issues?view=assigned"]')
    await assigned.trigger('click')
    expect(wrapper.emitted('navigate')).toEqual([['data-issues?view=assigned']])
    await wrapper.setProps({ routeQuery: 'view=assigned' })
    await flushPromises()
    expect(assigned.attributes('aria-current')).toBe('page')
    expect(views.findAll('[aria-current]')).toHaveLength(1)
    expect(getIssues).toHaveBeenLastCalledWith(expect.objectContaining({ owned_by_me: true }))
  })

  it('uses the Data Domain identity and a decorative Info icon in the filter panel', async () => {
    // Filter affordances share the catalogue symbols without adding spoken decoration to their labels.
    const wrapper = mount(DataIssuesOverview)
    await flushPromises()
    const domains = wrapper
      .findAllComponents(FilterDropdown)
      .find((filter) => filter.props('id') === 'issues-domains')!
    expect(domains.props('icon')).toBe(Network)
    expect(wrapper.get('#issues-domains-trigger').findComponent(Network).exists()).toBe(true)
    const help = wrapper.get('.issues-filter-help')
    expect(help.findComponent(Info).exists()).toBe(true)
    expect(help.get('svg').attributes('aria-hidden')).toBe('true')
    expect(help.text()).toBe('Filters apply to the list and counts.')
  })
  it('shows the page title without a governance eyebrow', async () => {
    const wrapper = mount(DataIssuesOverview)
    await flushPromises()
    expect(wrapper.get('h1').text()).toBe('Data issues')
    expect(wrapper.find('.page-header__eyebrow').exists()).toBe(false)
  })
})

describe('reported issues reuse', () => {
  it('locks the route reporter across combined filters, reset, pagination and export', async () => {
    getIssues.mockResolvedValueOnce({ ...page([issue]), total: 26, offset: 25 })
    const wrapper = mount(DataIssuesOverview, {
      props: {
        reporterId: 40,
        reporterName: 'Alex Owner',
        routeQuery:
          'severity=high&status=CLOSED&type=QUALITY&sort=newest&page=2&owner=1&view=assigned&unassigned=1',
      },
    })
    await flushPromises()
    expect(wrapper.find('.issues-hero').exists()).toBe(false)
    expect(wrapper.get('.issues-content').text()).toContain('Reported by Alex Owner')
    expect(wrapper.get('.issues-filters').text()).toContain('Alex Owner (locked)')
    expect(wrapper.find('#issues-owner').exists()).toBe(false)
    expect(getIssues).toHaveBeenLastCalledWith(
      expect.objectContaining({
        reporter_id: 40,
        reported_by_me: undefined,
        owned_by_me: undefined,
        owner_id: undefined,
        scope: undefined,
        unassigned: undefined,
        severities: ['high'],
        statuses: ['CLOSED'],
        categories: ['QUALITY'],
        sort: 'newest',
        offset: 25,
      }),
    )
    expect(getIssueSummary).toHaveBeenCalledTimes(1)
    expect(getIssueSummary).toHaveBeenCalledWith(expect.objectContaining({ reporter_id: 40 }))
    await wrapper.get('.issues-actions button').trigger('click')
    expect(downloadIssues).toHaveBeenCalledWith(
      expect.objectContaining({ reporter_id: 40, offset: undefined, limit: undefined }),
    )
    const status = wrapper
      .findAllComponents(FilterDropdown)
      .find((filter) => filter.props('id') === 'issues-statuses')!
    status.vm.$emit('update:modelValue', ['TRIAGE', 'CLOSED'])
    await flushPromises()
    const route = String(wrapper.emitted('navigate')?.[0]?.[0])
    expect(route).toContain('users/40/data-issues?')
    expect(route).toContain('status=TRIAGE&status=CLOSED')
    expect(route).not.toContain('owner=')
    await wrapper.setProps({ routeQuery: route.split('?')[1] })
    await flushPromises()
    expect(getIssues).toHaveBeenLastCalledWith(
      expect.objectContaining({ reporter_id: 40, statuses: ['TRIAGE', 'CLOSED'] }),
    )
    // A query typed just before recovery must survive route navigation and its pending debounce.
    await wrapper.get('#issue-search').setValue('Customer review')
    await wrapper.get('.marketplace-filter-panel__heading button').trigger('click')
    expect(wrapper.emitted('navigate')?.[1]).toEqual([
      'users/40/data-issues?q=Customer+review&sort=newest',
    ])
    await wrapper.setProps({ routeQuery: 'q=Customer+review&sort=newest' })
    await flushPromises()
    expect(getIssues).toHaveBeenLastCalledWith(
      expect.objectContaining({
        reporter_id: 40,
        severities: [],
        statuses: [],
        offset: 0,
        sort: 'newest',
      }),
    )
  })

  it('removes old rows during user loading and ignores late results from the previous user', async () => {
    const wrapper = mount(DataIssuesOverview, { props: { reporterId: 40 } })
    await flushPromises()
    expect(wrapper.text()).toContain(issue.title)
    let resolveOld!: (page: IssuePage) => void
    getIssues.mockImplementationOnce(
      () =>
        new Promise<IssuePage>((resolve) => {
          resolveOld = resolve
        }),
    )
    await wrapper.setProps({ routeQuery: 'severity=high' })
    let resolveNew!: (page: IssuePage) => void
    getIssues.mockImplementationOnce(
      () =>
        new Promise<IssuePage>((resolve) => {
          resolveNew = resolve
        }),
    )
    await wrapper.setProps({ reporterId: 41 })
    expect(wrapper.find('[aria-label="Loading issues"]').exists()).toBe(true)
    expect(wrapper.text()).not.toContain(issue.title)
    resolveOld(page([issue]))
    await flushPromises()
    expect(wrapper.text()).not.toContain(issue.title)
    resolveNew(page([]))
    await flushPromises()
    expect(wrapper.text()).toContain('No data issues found for this user')
    expect(getIssues).toHaveBeenLastCalledWith(expect.objectContaining({ reporter_id: 41 }))
  })

  it('preserves My Issues reported-by-me filtering and normal empty state', async () => {
    getIssues.mockResolvedValue(page([]))
    const wrapper = mount(DataIssuesOverview, { props: { reportedOnly: true } })
    await flushPromises()
    expect(wrapper.text()).toContain('No issues reported by you yet')
    await wrapper.get('.issues-filters input[type="checkbox"]').setValue(true)
    await flushPromises()
    expect(getIssues).toHaveBeenLastCalledWith(
      expect.objectContaining({
        reported_by_me: true,
        reporter_id: undefined,
        severities: ['critical'],
      }),
    )
    expect(wrapper.emitted('navigate')).toBeUndefined()
  })
})
