import { flushPromises, mount } from '@vue/test-utils'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import type { User } from '../../services/auth'
import type {
  DataUseContractMyCompletedReview,
  DataUseContractMyPendingReview,
} from '../../services/dataUseContracts'
import { chooseSelectOption } from '../../testUtils'
import MyTasksPage from './MyTasksPage.vue'

const wrappers: { unmount: () => void }[] = []
const user: User = {
  id: 7,
  username: 'alex',
  firstname: 'Alex',
  lastname: 'Example',
  email: 'alex@example.test',
  is_disabled: false,
  roles_and_responsibilities: [],
  role: 'guest',
}
const task: DataUseContractMyPendingReview = {
  approval_id: 90,
  task_type: 'data-use-contract-approval',
  contract_id: 12,
  reference: 'DUC-0012',
  use_case: {
    id: 42,
    name: 'Customer Churn Prediction',
    description: 'Predict customers at risk of churn',
  },
  data_product: {
    id: 18,
    name: 'Customer Master',
    icon: 'database',
    domain: { id: 2, name: 'Customer' },
  },
  submitted_by: { id: 8, display_name: 'Laura de Vries' },
  submitted_at: '2026-10-12T10:24:00Z',
  start_date: '2026-11-01',
  purpose: 'Reduce customer churn',
  justification: 'Improve customer retention',
  days_pending: 4,
  approval_status: 'pending',
}
const completedTask: DataUseContractMyCompletedReview = {
  approval_id: 91,
  task_type: 'data-use-contract-approval',
  contract_id: 13,
  reference: 'DUC-0013',
  use_case: {
    id: 43,
    name: 'Customer Churn Prediction',
    description: 'Predict customers at risk of churn',
  },
  data_product: {
    id: 19,
    name: 'Customer Events',
    icon: 'database',
    domain: { id: 2, name: 'Customer' },
  },
  approval_status: 'approved',
  decision_date: '2026-10-12T10:24:00Z',
}
function setup(
  options: {
    empty?: boolean
    listError?: boolean
    ducCountError?: boolean
    ducCount?: number
    ownershipError?: boolean
    ownershipCountError?: boolean
    ownershipCount?: number
    ownershipCompletedCount?: number
    ownershipItems?: boolean
    ownershipCompletedItems?: boolean
    ducCompletedCount?: number
    completedItems?: boolean
    actionStatus?: number
  } = {},
) {
  let decided = false
  const fetch = vi.fn((input: RequestInfo | URL, init?: RequestInit) => {
    const url = new URL(String(input), 'http://localhost')
    if (init?.method === 'POST') {
      if (options.actionStatus)
        return Promise.resolve(
          Response.json(
            {
              detail:
                options.actionStatus === 403
                  ? 'Only the responsible data product owner can decide'
                  : 'Already decided',
            },
            { status: options.actionStatus },
          ),
        )
      decided = true
      return Promise.resolve(Response.json({ id: 12 }))
    }
    if (url.pathname.endsWith('/ownership-tasks/me/summary'))
      return Promise.resolve(
        options.ownershipCountError
          ? Response.json({ detail: 'Ownership unavailable.' }, { status: 503 })
          : Response.json({
              open: options.empty || decided ? 0 : (options.ownershipCount ?? 0),
              completed: options.ownershipCompletedCount ?? 0,
            }),
      )
    if (url.pathname.endsWith('/ownership-tasks/me'))
      return Promise.resolve(
        options.ownershipError
          ? Response.json({ detail: 'Ownership unavailable.' }, { status: 503 })
          : Response.json({
              items:
                url.searchParams.get('status') === 'completed'
                  ? options.ownershipCompletedItems
                    ? [
                        {
                          task_id: 51,
                          id: 18,
                          name: 'Customer Master',
                          domain_name: 'Customer',
                          status: 'completed',
                          assigned_at: '2026-10-01T10:00:00Z',
                          completed_at: '2026-10-12T10:24:00Z',
                        },
                      ]
                    : []
                  : options.ownershipItems
                    ? [
                        {
                          task_id: 52,
                          id: 18,
                          name: 'Customer Master',
                          domain_name: 'Customer',
                          status: 'pending',
                          assigned_at: null,
                          completed_at: null,
                        },
                      ]
                    : [],
              total:
                url.searchParams.get('status') === 'completed'
                  ? (options.ownershipCompletedCount ?? 0)
                  : options.empty || decided
                    ? 0
                    : (options.ownershipCount ?? 0),
            }),
      )
    if (url.pathname === '/api/domains')
      return Promise.resolve(
        Response.json([
          { id: 10, name: 'International' },
          { id: 2, name: 'Customer', parent_domain_id: 10 },
        ]),
      )
    if (url.pathname === '/api/data-issues/summary')
      return Promise.resolve(
        Response.json({
          total: 2,
          unassigned: 0,
          overdue: 0,
          awaiting_verification: 0,
          by_status: {},
          by_closure_outcome: {},
        }),
      )
    if (url.pathname === '/api/data-issues/filter-options')
      return Promise.resolve(Response.json({ domains: [], owners: [] }))
    if (url.pathname === '/api/data-issues')
      return Promise.resolve(Response.json({ items: [], total: 0, offset: 0, limit: 25 }))
    if (url.pathname.endsWith('/reviews/me/summary'))
      return Promise.resolve(
        options.ducCountError
          ? Response.json({ detail: 'Count unavailable.' }, { status: 503 })
          : Response.json({
              pending: options.empty || decided ? 0 : (options.ducCount ?? 1),
              approved: 0,
              rejected: 0,
              completed_by_me: options.ducCompletedCount ?? (decided ? 1 : 0),
            }),
      )
    if (url.pathname.endsWith('/completed-reviews/me'))
      return Promise.resolve(
        options.completedItems
          ? Response.json({
              items: [completedTask],
              total: options.ducCompletedCount ?? 1,
              page: Number(url.searchParams.get('page') ?? 1),
              page_size: Number(url.searchParams.get('page_size') ?? 5),
              total_pages: 1,
            })
          : Response.json({ items: [], total: 0, page: 1, page_size: 5, total_pages: 0 }),
      )
    if (url.pathname.endsWith('/pending-reviews/me'))
      return Promise.resolve(
        options.listError
          ? Response.json({ detail: 'Tasks unavailable.' }, { status: 503 })
          : Response.json({
              items: options.empty || decided ? [] : [task],
              total: options.empty || decided ? 0 : (options.ducCount ?? 1),
              page: 1,
              page_size: 5,
              total_pages: 1,
            }),
      )
    throw new Error(`Unexpected request: ${url}`)
  })
  vi.stubGlobal('fetch', fetch)
  return fetch
}
const originalShowModal = Object.getOwnPropertyDescriptor(HTMLDialogElement.prototype, 'showModal')
const originalClose = Object.getOwnPropertyDescriptor(HTMLDialogElement.prototype, 'close')
beforeEach(() => {
  Object.defineProperty(HTMLDialogElement.prototype, 'showModal', {
    configurable: true,
    value(this: HTMLDialogElement) {
      this.setAttribute('open', '')
    },
  })
  Object.defineProperty(HTMLDialogElement.prototype, 'close', {
    configurable: true,
    value(this: HTMLDialogElement) {
      this.removeAttribute('open')
    },
  })
})
afterEach(() => {
  wrappers.splice(0).forEach((wrapper) => wrapper.unmount())
  vi.unstubAllGlobals()
  vi.restoreAllMocks()
  vi.useRealTimers()
  if (originalShowModal)
    Object.defineProperty(HTMLDialogElement.prototype, 'showModal', originalShowModal)
  else delete (HTMLDialogElement.prototype as Partial<HTMLDialogElement>).showModal
  if (originalClose) Object.defineProperty(HTMLDialogElement.prototype, 'close', originalClose)
  else delete (HTMLDialogElement.prototype as Partial<HTMLDialogElement>).close
})
function render(routeQuery = '') {
  const wrapper = mount(MyTasksPage, {
    props: { currentUser: user, routeQuery },
    attachTo: document.body,
  })
  wrappers.push(wrapper)
  return wrapper
}

describe('My tasks', () => {
  it('uses the shared landing geometry and contract identity with text-free task artwork', async () => {
    setup()
    const wrapper = render()
    await flushPromises()
    const hero = wrapper.get('.marketplace-page-frame > .entity-hero--bleed')
    expect(hero.attributes('data-entity-theme')).toBe('data_use_contract')
    expect(hero.attributes('style')).toContain('hero-my-tasks-calm.svg')
    expect(hero.get('.app-breadcrumb--overlay').attributes('data-breadcrumb-placement')).toBe(
      'integrated',
    )
    expect(hero.find('.container.page-header--hero.page-header--browse').exists()).toBe(true)
    expect(hero.get('.marketplace-page-header').attributes('data-header-variant')).toBe('banner')
    const icon = hero.get('.entity-hero-icon')
    expect(icon.classes()).toEqual(
      expect.arrayContaining(['entity-icon', 'entity-icon--soft', 'entity-icon--xl']),
    )
    expect(icon.attributes('data-entity-icon')).toBe('scroll-text')
    expect(icon.attributes('style')).toContain('var(--entity-data-use-contract-color)')
    expect(wrapper.findAll('h1')).toHaveLength(1)
    expect(wrapper.get('#my-tasks-title').text()).toBe('My tasks')
    expect(
      wrapper.get('.task-main').element.closest('.marketplace-page-frame__content'),
    ).not.toBeNull()
  })

  it('shows only the signed-in owner’s open issues without Domain and Owner filters', async () => {
    const fetch = setup()
    const wrapper = render()
    await flushPromises()
    expect(wrapper.get('[aria-label^="Open data issues"] strong').text()).toBe('2')
    await wrapper.get('[aria-label^="Open data issues"]').trigger('click')
    await vi.dynamicImportSettled()
    await flushPromises()
    expect(wrapper.find('.issues-content').exists()).toBe(true)
    expect(wrapper.find('#issues-domains').exists()).toBe(false)
    expect(wrapper.find('#issues-owner').exists()).toBe(false)
    expect(wrapper.find('.issues-views').exists()).toBe(false)
    expect(wrapper.find('#task-panel-duc').exists()).toBe(false)
    const requests = fetch.mock.calls
      .map(([input]) => new URL(String(input), 'http://localhost'))
      .filter((url) => ['/api/data-issues', '/api/data-issues/summary'].includes(url.pathname))
    expect(requests.length).toBeGreaterThan(2)
    expect(
      requests.every(
        (url) =>
          url.searchParams.get('owner_id') === '7' && url.searchParams.get('scope') === 'open',
      ),
    ).toBe(true)
  })
  it('keeps task categories visible with unknown counts while queues are loading', async () => {
    vi.stubGlobal(
      'fetch',
      vi.fn(() => new Promise<Response>(() => {})),
    )
    const wrapper = render()
    await wrapper.vm.$nextTick()
    expect(wrapper.get('[aria-label^="Open actions"] strong').text()).toBe('—')
    expect(wrapper.get('#task-tab-ownership .marketplace-page-navigation__count').text()).toBe('—')
    expect(wrapper.get('#task-tab-duc .marketplace-page-navigation__count').text()).toBe('—')
    expect(wrapper.get('#task-panel-ownership').text()).toContain('Loading ownership requests')
    expect(wrapper.get('#task-panel-duc').text()).toContain('Loading your tasks')
  })

  it('shows only the selected task type and combines authoritative outstanding counts', async () => {
    setup({ ownershipCount: 2, ownershipItems: true })
    const wrapper = render()
    await flushPromises()
    expect(wrapper.get('[aria-label^="Open actions"] strong').text()).toBe('3')
    expect(wrapper.get('#task-tab-ownership .marketplace-page-navigation__count').text()).toBe('2')
    expect(wrapper.get('#task-tab-duc .marketplace-page-navigation__count').text()).toBe('1')
    expect(wrapper.get('#task-panel-ownership').isVisible()).toBe(true)
    expect(wrapper.get('#task-panel-ownership').findAll('tbody tr')).toHaveLength(1)
    expect(wrapper.get('#task-panel-duc').isVisible()).toBe(false)

    await wrapper.get('#task-tab-ownership').trigger('keydown', { key: 'ArrowRight' })
    expect(wrapper.get('#task-tab-duc').attributes('aria-selected')).toBe('true')
    expect(wrapper.get('#task-panel-ownership').isVisible()).toBe(false)
    expect(wrapper.get('#task-panel-duc').isVisible()).toBe(true)
    expect(wrapper.get('#task-panel-duc').findAll('tbody tr')).toHaveLength(1)
    expect(wrapper.get('#task-panel-duc').text()).toContain(task.use_case.name)
    expect(wrapper.get('#task-panel-duc').text()).not.toContain('Laura de Vries')
  })

  it('switches complete views and counts while preserving the selected task type', async () => {
    setup({
      ownershipCount: 2,
      ownershipCompletedCount: 4,
      ownershipItems: true,
      ownershipCompletedItems: true,
      ducCount: 1,
      ducCompletedCount: 7,
      completedItems: true,
    })
    const wrapper = render()
    await flushPromises()
    const summaries = wrapper.findAll('.task-status-summary')
    expect(summaries[0]?.attributes('aria-pressed')).toBe('true')
    expect(summaries[1]?.attributes('aria-pressed')).toBe('false')
    expect(wrapper.get('[aria-label^="Open actions"] strong').text()).toBe('3')
    expect(wrapper.get('#task-tab-ownership .marketplace-page-navigation__count').text()).toBe('2')
    expect(wrapper.get('#task-tab-duc .marketplace-page-navigation__count').text()).toBe('1')

    await summaries[1]?.trigger('click')
    await flushPromises()
    expect(wrapper.get('#task-tab-ownership').attributes('aria-selected')).toBe('true')
    expect(wrapper.get('[aria-label^="Completed actions"] strong').text()).toBe('11')
    expect(wrapper.get('#task-tab-ownership .marketplace-page-navigation__count').text()).toBe('4')
    expect(wrapper.get('#task-tab-duc .marketplace-page-navigation__count').text()).toBe('7')
    expect(wrapper.get('#task-panel-ownership').text()).toContain('Acknowledged')
    expect(wrapper.get('#task-panel-ownership').text()).toContain('Assigned on')
    expect(wrapper.get('#task-panel-ownership').text()).toContain('Completed on')
    expect(
      wrapper
        .get('#task-panel-ownership')
        .find('button[aria-label^="Acknowledge ownership"]')
        .exists(),
    ).toBe(false)

    await wrapper.get('#task-tab-duc').trigger('click')
    await flushPromises()
    expect(wrapper.get('#task-panel-duc').findAll('tbody tr')).toHaveLength(1)
    expect(wrapper.get('#task-panel-duc').text()).toContain('Customer Events')
    expect(wrapper.get('#task-panel-duc').text()).toContain('Approved')
    expect(wrapper.get('#task-panel-duc').text()).toContain('Decision date')
    expect(wrapper.get('#task-panel-duc').find('.task-approve').exists()).toBe(false)
    expect(wrapper.get('#task-panel-duc').find('.task-reject').exists()).toBe(false)

    await wrapper.get('.task-status-summary').trigger('click')
    await flushPromises()
    expect(wrapper.get('#task-tab-duc').attributes('aria-selected')).toBe('true')
    expect(wrapper.get('#task-tab-ownership .marketplace-page-navigation__count').text()).toBe('2')
    expect(wrapper.get('#task-tab-duc .marketplace-page-navigation__count').text()).toBe('1')
    expect(wrapper.get('#task-panel-duc').find('.task-approve').exists()).toBe(true)
  })

  it('uses the unfiltered actionable queue total for the DUC tab count', async () => {
    const fetch = setup()
    const wrapper = render('search=churn&domain_id=2')
    await flushPromises()
    expect(wrapper.get('#task-tab-duc .marketplace-page-navigation__count').text()).toBe('1')
    const countRequest = fetch.mock.calls
      .map(([url]) => new URL(String(url), 'http://localhost'))
      .find((url) => url.pathname.endsWith('/reviews/me/summary'))
    expect(countRequest?.pathname).toBe('/api/data-use-contracts/reviews/me/summary')
    await wrapper.get('#task-tab-duc').trigger('click')
    expect(wrapper.get('#task-panel-duc').findAll('tbody tr')).toHaveLength(1)
    for (const text of [
      'DUC-0012',
      task.use_case.name,
      'Customer Master',
      'Customer',
      'Requested on',
      'Needed by',
    ])
      expect(wrapper.text()).toContain(text)
    expect(wrapper.get('a[href="#products/18"]').text()).toBe('Customer Master')
    expect(wrapper.get('a[href="#data-use-contracts/12"]').text()).toBe('DUC-0012')
    const url = fetch.mock.calls
      .map(([input]) => new URL(String(input), 'http://localhost'))
      .find((request) => request.pathname.endsWith('/pending-reviews/me'))
    expect(url?.pathname).toBe('/api/data-use-contracts/pending-reviews/me')
    expect(Object.fromEntries(url?.searchParams ?? [])).toEqual({
      search: 'churn',
      domain_id: '2',
      page: '1',
      page_size: '5',
      sort_by: 'submitted_at',
      sort_direction: 'asc',
    })
    expect(fetch).toHaveBeenCalledTimes(6)
  })

  it('approves the exact product, refreshes counts and removes the task with success feedback', async () => {
    const fetch = setup()
    const wrapper = render()
    await flushPromises()
    await wrapper.get('#task-tab-duc').trigger('click')
    await wrapper.get('button.task-approve').trigger('click')
    await flushPromises()
    expect(wrapper.get('dialog').text()).toContain(task.purpose)
    await wrapper.get('textarea').setValue('  Reviewed purpose  ')
    await wrapper.get('dialog form').trigger('submit')
    await flushPromises()
    const post = fetch.mock.calls.find(([, init]) => init?.method === 'POST')
    expect(post?.[0]).toBe('/api/data-use-contracts/12/data-products/18/approve')
    expect(JSON.parse(String(post?.[1]?.body))).toEqual({ approval_comment: 'Reviewed purpose' })
    expect(wrapper.find('dialog').exists()).toBe(false)
    expect(wrapper.text()).toContain("You're all caught up")
    expect(wrapper.get('.task-notice').text()).toContain('approved')
    expect(wrapper.get('[aria-label^="Open actions"] strong').text()).toBe('0')
    expect(wrapper.get('[aria-label^="Completed actions"] strong').text()).toBe('1')
    expect(wrapper.get('#task-tab-duc .marketplace-page-navigation__count').text()).toBe('0')
    expect(wrapper.emitted('countChange')?.slice(-1)[0]).toEqual([0])
  })

  it('requires a nonblank rejection reason and sends it to the reject endpoint', async () => {
    const fetch = setup()
    const wrapper = render()
    await flushPromises()
    await wrapper.get('#task-tab-duc').trigger('click')
    await wrapper.get('.task-reject').trigger('click')
    await flushPromises()
    await wrapper.get('textarea').setValue(' \n ')
    expect(wrapper.get('dialog button[type="submit"]').attributes('disabled')).toBeDefined()
    await wrapper.get('dialog form').trigger('submit')
    expect(fetch.mock.calls.some(([, init]) => init?.method === 'POST')).toBe(false)
    await wrapper.get('textarea').setValue('Not appropriate')
    await wrapper.get('dialog form').trigger('submit')
    await flushPromises()
    expect(fetch.mock.calls.find(([, init]) => init?.method === 'POST')?.[0]).toBe(
      '/api/data-use-contracts/12/data-products/18/reject',
    )
    expect(wrapper.get('.task-notice').text()).toContain('rejected')
  })

  it('keeps authorization errors in the dialog without claiming success', async () => {
    setup({ actionStatus: 403 })
    const wrapper = render()
    await flushPromises()
    await wrapper.get('#task-tab-duc').trigger('click')
    await wrapper.get('.task-approve').trigger('click')
    await flushPromises()
    await wrapper.get('dialog form').trigger('submit')
    await flushPromises()
    expect(wrapper.get('dialog [role="alert"]').text()).toContain('responsible data product owner')
    expect(wrapper.get('#task-panel-duc').findAll('tbody tr')).toHaveLength(1)
    expect(wrapper.find('.task-notice').exists()).toBe(false)
  })

  it('reports conflicts and refreshes the queue instead of retrying a stale decision', async () => {
    const fetch = setup({ actionStatus: 409 })
    const wrapper = render()
    await flushPromises()
    await wrapper.get('#task-tab-duc').trigger('click')
    await wrapper.get('.task-approve').trigger('click')
    await flushPromises()
    await wrapper.get('dialog form').trigger('submit')
    await flushPromises()
    expect(wrapper.find('dialog').exists()).toBe(false)
    expect(wrapper.get('[role="alert"]').text()).toContain('Your decision was not saved')
    expect(
      fetch.mock.calls.filter(([url]) => String(url).includes('pending-reviews/me')),
    ).toHaveLength(2)
  })

  it('distinguishes empty results, queue failure and count failure with retry', async () => {
    setup({ empty: true, ducCountError: true })
    const wrapper = render()
    await flushPromises()
    expect(wrapper.get('[aria-label^="Open actions"] strong').text()).toBe('—')
    expect(wrapper.get('#task-tab-ownership .marketplace-page-navigation__count').text()).toBe('0')
    expect(wrapper.get('#task-tab-duc .marketplace-page-navigation__count').text()).toBe('—')
    await wrapper.get('#task-tab-duc').trigger('click')
    expect(wrapper.get('#task-panel-ownership').text()).toContain("You're all caught up")
    expect(wrapper.get('#task-panel-ownership .task-empty-state h2').text()).toBe(
      "You're all caught up",
    )
    expect(wrapper.findAll('#task-panel-ownership .task-empty-state > svg')).toHaveLength(1)
    expect(wrapper.get('#task-panel-duc').text()).toContain("You're all caught up")
    expect(wrapper.get('#task-panel-duc .task-empty-state h2').text()).toBe("You're all caught up")
    expect(wrapper.findAll('#task-panel-duc .task-empty-state > svg')).toHaveLength(1)
    expect(wrapper.get('#task-panel-duc').text()).toContain(
      'There are no Data Use Contract approvals waiting for your decision.',
    )
    expect(wrapper.get('[role="alert"]').text()).toContain('Count unavailable.')
    expect(wrapper.find('.task-approve').exists()).toBe(false)
    await wrapper.findAll('.task-status-summary')[1]?.trigger('click')
    await flushPromises()
    expect(wrapper.get('#task-panel-ownership .task-empty-state h2').text()).toBe(
      'No completed actions yet',
    )
    expect(wrapper.get('#task-panel-ownership').text()).toContain(
      'You have not completed any ownership acknowledgements yet.',
    )
    await wrapper.get('#task-tab-duc').trigger('click')
    await flushPromises()
    expect(wrapper.get('#task-panel-duc .task-empty-state h2').text()).toBe(
      'No completed actions yet',
    )
    expect(wrapper.get('#task-panel-duc').text()).toContain(
      'You have not completed any Data Use Contract approval actions yet.',
    )
    await wrapper.findAll('.task-status-summary')[0]?.trigger('click')
    await flushPromises()
    setup({ listError: true })
    await wrapper.setProps({ routeQuery: 'search=customer' })
    await flushPromises()
    await wrapper.get('#task-tab-duc').trigger('click')
    expect(wrapper.get('.task-state [role="alert"]').text()).toBe('Tasks unavailable.')
    expect(wrapper.get('#task-panel-duc').text()).not.toContain("You're all caught up")
    setup()
    await wrapper.get('.task-state button').trigger('click')
    await flushPromises()
    expect(wrapper.get('#task-panel-duc').findAll('tbody tr')).toHaveLength(1)
  })

  it('does not turn failed queue counts into zero outstanding actions', async () => {
    setup({
      ownershipError: true,
      ownershipCountError: true,
      ducCountError: true,
    })
    const wrapper = render()
    await flushPromises()
    expect(wrapper.get('[aria-label^="Open actions"] strong').text()).toBe('—')
    expect(wrapper.get('#task-tab-ownership .marketplace-page-navigation__count').text()).toBe('—')
    expect(wrapper.get('#task-tab-duc .marketplace-page-navigation__count').text()).toBe('—')

    await wrapper.get('#task-tab-duc').trigger('click')
    const ownershipError = wrapper
      .findAll('.task-error')
      .find((message) => message.text().includes('Ownership acknowledgement tasks'))
    expect(ownershipError?.text()).toContain("couldn't be loaded")
    expect(ownershipError?.get('button').text()).toBe('Retry ownership tasks')
  })

  it('resets pagination on filters/sort and clears them using route navigation', async () => {
    setup()
    const wrapper = render('page=2&search=churn')
    await flushPromises()
    await wrapper.get('#task-tab-duc').trigger('click')
    await chooseSelectOption(wrapper, 'task-domain', 'Customer')
    expect(wrapper.emitted('navigate')?.slice(-1)[0]).toEqual(['my-tasks?search=churn&domain_id=2'])
    await wrapper.setProps({ routeQuery: 'search=churn&domain_id=2' })
    await chooseSelectOption(wrapper, 'task-sort', 'Newest first')
    expect(wrapper.emitted('navigate')?.slice(-1)[0]).toEqual([
      'my-tasks?search=churn&domain_id=2&sort=newest',
    ])
    await wrapper.get('.task-clear').trigger('click')
    expect(wrapper.emitted('navigate')?.slice(-1)[0]).toEqual(['my-tasks'])
  })

  it('does not double submit while a decision is in flight', async () => {
    const fetch = setup()
    const wrapper = render()
    await flushPromises()
    await wrapper.get('#task-tab-duc').trigger('click')
    await wrapper.get('.task-approve').trigger('click')
    await flushPromises()
    let finish!: (response: Response) => void
    fetch.mockImplementationOnce(
      () =>
        new Promise((resolve) => {
          finish = resolve
        }),
    )
    await wrapper.get('dialog form').trigger('submit')
    await wrapper.get('dialog form').trigger('submit')
    expect(wrapper.get('dialog button[type="submit"]').attributes('disabled')).toBeDefined()
    expect(fetch.mock.calls.filter(([, init]) => init?.method === 'POST')).toHaveLength(1)
    finish(Response.json({ id: 12 }))
    await flushPromises()
  })
})

it('shows the requester identity in the approval decision dialog', async () => {
  const previous = task.submitted_by
  task.submitted_by = { id: 8, display_name: 'Portfolio analysis agent', kind: 'agent' }
  try {
    setup()
    const wrapper = mount(MyTasksPage, { props: { currentUser: user, routeQuery: '' } })
    wrappers.push(wrapper)
    await flushPromises()
    await wrapper.get('#task-tab-duc').trigger('click')
    await wrapper.get('.task-approve').trigger('click')
    await flushPromises()
    expect(wrapper.text()).toContain('Portfolio analysis agent')
    expect(wrapper.find('.owner-avatar svg.lucide-bot').exists()).toBe(true)
    expect(wrapper.text()).not.toContain('External agent · MCP request')
    expect(wrapper.find('a[href="#users/8"]').exists()).toBe(false)
  } finally {
    task.submitted_by = previous
  }
})
