import { confirmAction } from '../../composables/useActionConfirmation'
import { flushPromises, mount } from '@vue/test-utils'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import UsersOverview from './UsersOverview.vue'
import EditUserPage from './EditUserPage.vue'
import { chooseSelectOption, flushAsyncViews, managedUserPageFixture } from '../../testUtils'

const alice = {
  id: 1,
  username: 'alice',
  firstname: 'Alice',
  lastname: 'Example',
  email: 'alice@example.com',
  is_disabled: false,
  last_login_at: '2026-10-28T11:00:00Z',
  roles_and_responsibilities: [],
  role: 'admin' as const,
}
const users = [
  alice,
  {
    id: 2,
    username: 'bob',
    firstname: 'Bob',
    lastname: 'Example',
    email: 'bob@example.com',
    is_disabled: false,
    last_login_at: null,
    roles_and_responsibilities: [],
    role: 'guest' as const,
    open_issue_count: 7,
  },
  {
    id: 3,
    username: 'carol',
    firstname: 'Carol',
    lastname: 'Example',
    email: 'carol@example.com',
    is_disabled: false,
    last_login_at: null,
    roles_and_responsibilities: [],
    role: 'guest' as const,
  },
]
const domains = [
  { id: 10, name: 'Finance', description: 'Finance data', functional_owner_id: 1 },
  { id: 11, name: 'Risk', description: 'Risk data', functional_owner_id: 2 },
]

function jsonResponse(body: unknown): Response {
  return new Response(JSON.stringify(body), {
    status: 200,
    headers: { 'Content-Type': 'application/json' },
  })
}

const originalShowModal = Object.getOwnPropertyDescriptor(HTMLDialogElement.prototype, 'showModal')
const originalClose = Object.getOwnPropertyDescriptor(HTMLDialogElement.prototype, 'close')
beforeEach(() => {
  // jsdom models modal state; browser tests verify real focus and keyboard behavior.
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
  // Restore native prototypes so other component suites retain their own dialog setup.
  vi.unstubAllGlobals()
  vi.restoreAllMocks()
  if (originalShowModal)
    Object.defineProperty(HTMLDialogElement.prototype, 'showModal', originalShowModal)
  else delete (HTMLDialogElement.prototype as Partial<HTMLDialogElement>).showModal
  if (originalClose) Object.defineProperty(HTMLDialogElement.prototype, 'close', originalClose)
  else delete (HTMLDialogElement.prototype as Partial<HTMLDialogElement>).close
})

describe('UsersOverview', () => {
  it('opens the compact Domain tree and preserves exact parent and child directory filters', async () => {
    const fetcher = vi.fn().mockImplementation(async (url: string) =>
      jsonResponse(
        url.startsWith('/api/domains?')
          ? [
              { ...domains[0], parent_domain_id: null },
              { ...domains[1], parent_domain_id: domains[0].id },
            ]
          : managedUserPageFixture(users),
      ),
    )
    vi.stubGlobal('fetch', fetcher)
    const wrapper = mount(UsersOverview, { props: { currentUser: alice }, attachTo: document.body })
    await flushPromises()
    await wrapper.get('#filter-by-domain').trigger('click')
    await flushAsyncViews()
    expect(document.querySelector('input[type="radio"][value=\'"11"\']')).toBeNull()
    document.querySelector<HTMLButtonElement>('[aria-label="Expand Finance"]')!.click()
    await flushPromises()
    expect(document.querySelector('input[type="radio"][value=\'"11"\']')).not.toBeNull()
    expect(fetcher).toHaveBeenCalledTimes(2)
    await wrapper.get('#filter-by-domain').trigger('click')
    await chooseSelectOption(wrapper, 'filter-by-domain', 'Risk')
    await vi.waitFor(() => expect(fetcher.mock.calls.slice(-1)[0]?.[0]).toContain('domain_id=11'))
    await chooseSelectOption(wrapper, 'filter-by-domain', 'Finance')
    await vi.waitFor(() => expect(fetcher.mock.calls.slice(-1)[0]?.[0]).toContain('domain_id=10'))
    await chooseSelectOption(wrapper, 'filter-by-domain', 'All domains')
    await vi.waitFor(() => expect(fetcher.mock.calls.slice(-1)[0]?.[0]).not.toContain('domain_id'))
    await wrapper.get('#filter-by-role').trigger('click')
    expect(document.querySelector('[role="listbox"]')).not.toBeNull()
    wrapper.unmount()
  })

  it('shows assigned open issue counts, including zero, and preserves them after edits', async () => {
    vi.stubGlobal(
      'fetch',
      vi
        .fn()
        .mockResolvedValueOnce(jsonResponse(managedUserPageFixture(users)))
        .mockResolvedValueOnce(jsonResponse(domains)),
    )
    const wrapper = mount(UsersOverview, {
      props: { currentUser: alice },
      global: { stubs: { EditUserPage: true } },
    })
    await flushPromises()
    expect(wrapper.findAll('thead th').map((header) => header.text())).toContain('Open issues')
    expect(wrapper.findAll('tbody .user-issue-count').map((cell) => cell.text())).toEqual([
      '0',
      '7',
      '0',
    ])
    await wrapper.get('[aria-label="Edit bob"]').trigger('click')
    wrapper.getComponent(EditUserPage).vm.$emit('saved', {
      ...alice,
      id: 2,
      username: 'bob',
      firstname: 'Updated',
    })
    await flushPromises()
    expect(wrapper.findAll('tbody .user-issue-count').map((cell) => cell.text())).toEqual([
      '0',
      '7',
      '0',
    ])
    wrapper.unmount()
  })

  it('shares the full-width landing header and existing people identity', async () => {
    vi.stubGlobal(
      'fetch',
      vi
        .fn()
        .mockResolvedValueOnce(jsonResponse(managedUserPageFixture(users)))
        .mockResolvedValueOnce(jsonResponse(domains)),
    )
    const wrapper = mount(UsersOverview, { props: { currentUser: alice } })
    await flushPromises()
    const hero = wrapper.get('.marketplace-page-frame > .entity-hero--bleed')
    expect(hero.attributes('data-hero-family')).toBe('user')
    expect(hero.attributes('data-hero-variant')).toBe('graphical')
    expect(hero.attributes('style')).toContain('hero-users-calm.svg')
    expect(hero.get('.app-breadcrumb--overlay').attributes('data-breadcrumb-placement')).toBe(
      'integrated',
    )
    expect(hero.find('.container.page-header--hero.page-header--browse').exists()).toBe(true)
    expect(hero.get('.marketplace-page-header').attributes('data-header-variant')).toBe('banner')
    const icon = hero.get('.entity-hero-icon')
    expect(icon.classes()).toEqual(
      expect.arrayContaining(['entity-icon', 'entity-icon--soft', 'entity-icon--xl']),
    )
    expect(icon.attributes('data-entity-icon')).toBe('user-round')
    expect(icon.attributes('style')).toContain('var(--entity-tag-color)')
    expect(wrapper.findAll('h1')).toHaveLength(1)
    expect(wrapper.get('#users-title').text()).toBe('Marketplace users')
    expect(
      wrapper.get('.users-page').element.closest('.marketplace-page-frame__content'),
    ).not.toBeNull()
    wrapper.unmount()
  })

  it('disables instead of deleting and keeps the owner in a visibly marked row', async () => {
    // The alternative action preserves the directory record and never calls DELETE.
    vi.spyOn(Date, 'now').mockReturnValue(Date.parse('2026-10-28T12:00:00Z'))
    const fetchMock = vi
      .fn()
      .mockResolvedValueOnce(jsonResponse(managedUserPageFixture(users)))
      .mockResolvedValueOnce(jsonResponse(domains))
      .mockResolvedValueOnce(
        jsonResponse({ ...users[1], is_disabled: true, open_issue_count: undefined }),
      )
    vi.stubGlobal('fetch', fetchMock)
    const wrapper = mount(UsersOverview, { props: { currentUser: alice } })
    await flushPromises()
    await wrapper.get('[aria-label="Delete bob"]').trigger('click')
    await wrapper
      .get('dialog .button:not(.button-secondary):not(.user-delete-dialog__delete)')
      .trigger('click')
    await flushPromises()
    expect(fetchMock).toHaveBeenLastCalledWith(
      '/api/users/2/status',
      expect.objectContaining({
        method: 'PATCH',
        body: JSON.stringify({ is_disabled: true }),
      }),
    )
    expect(wrapper.findAll('tbody tr')).toHaveLength(3)
    expect(wrapper.get('.user-row--disabled').text()).toContain('Disabled')
    expect(wrapper.get('.user-row--disabled').text()).toContain('bob')
    expect(wrapper.get('.user-row--disabled .user-issue-count').text()).toBe('7')
    expect(wrapper.get('tbody tr:first-child').text()).toContain('Active')
    expect(wrapper.get('tbody tr:first-child').text()).toContain('1 hour ago')
    expect(wrapper.get('tbody tr:first-child time').attributes('title')).toBeTruthy()
    expect(wrapper.get('.user-row--disabled').text()).toContain('Never')
    expect(wrapper.get('dialog').element.open).toBe(false)
    wrapper.unmount()
  })

  it('filters account status on the paginated server query', async () => {
    const disabledUser = { ...users[2], is_disabled: true }
    const fetchMock = vi
      .fn()
      .mockResolvedValueOnce(jsonResponse(managedUserPageFixture(users)))
      .mockResolvedValueOnce(jsonResponse(domains))
      .mockResolvedValueOnce(jsonResponse(managedUserPageFixture([disabledUser], 1, 3)))
    vi.stubGlobal('fetch', fetchMock)
    const wrapper = mount(UsersOverview, { props: { currentUser: alice } })
    await flushPromises()

    await chooseSelectOption(wrapper, 'filter-by-account-status', 'Disabled accounts')
    await vi.waitFor(() => expect(fetchMock).toHaveBeenCalledTimes(3))

    expect(fetchMock.mock.calls[2]?.[0]).toBe(
      '/api/admin/users?offset=0&limit=25&account_status=disabled',
    )
    expect(wrapper.text()).toContain('Last login')
    wrapper.unmount()
  })

  it('keeps failures in the warning dialog so the administrator can retry or disable', async () => {
    // A deletion conflict must not silently remove a user or dismiss the safer alternative.
    const fetchMock = vi
      .fn()
      .mockResolvedValueOnce(jsonResponse(managedUserPageFixture(users)))
      .mockResolvedValueOnce(jsonResponse(domains))
      .mockResolvedValueOnce(
        new Response(JSON.stringify({ detail: 'User still owns content' }), { status: 409 }),
      )
    vi.stubGlobal('fetch', fetchMock)
    const wrapper = mount(UsersOverview, { props: { currentUser: alice } })
    await flushPromises()
    await wrapper.get('[aria-label="Delete bob"]').trigger('click')
    await wrapper.get('.user-delete-dialog__delete').trigger('click')
    await flushPromises()
    expect(wrapper.get('dialog [role="alert"]').text()).toBe('User still owns content')
    expect(wrapper.get('dialog').element.open).toBe(true)
    expect(wrapper.get('dialog').text()).toContain('Disable user instead')
    expect(wrapper.findAll('tbody tr')).toHaveLength(3)
    wrapper.unmount()
  })

  it('deletes only after the explicit permanent-delete action', async () => {
    // Opening the warning is read-only; only confirmation removes the account.
    const fetchMock = vi
      .fn()
      .mockResolvedValueOnce(jsonResponse(managedUserPageFixture(users)))
      .mockResolvedValueOnce(jsonResponse(domains))
      .mockResolvedValueOnce(new Response(null, { status: 204 }))
      .mockResolvedValueOnce(jsonResponse(managedUserPageFixture([users[0], users[2]])))
    vi.stubGlobal('fetch', fetchMock)
    const wrapper = mount(UsersOverview, { props: { currentUser: alice } })
    await flushPromises()
    await wrapper.get('[aria-label="Delete bob"]').trigger('click')
    expect(fetchMock).toHaveBeenCalledTimes(2)
    await wrapper.get('.user-delete-dialog__delete').trigger('click')
    await flushPromises()
    expect(wrapper.findAll('tbody tr')).toHaveLength(2)
    expect(wrapper.get('dialog').element.open).toBe(false)
    wrapper.unmount()
  })
  it('filters by supported platform roles and technical responsibilities', async () => {
    vi.stubGlobal(
      'fetch',
      vi
        .fn()
        .mockResolvedValueOnce(jsonResponse(managedUserPageFixture(users)))
        .mockResolvedValueOnce(jsonResponse(domains)),
    )
    const wrapper = mount(UsersOverview, { props: { currentUser: alice } })
    await flushPromises()

    await wrapper.get('[aria-label="Filter by role"]').trigger('click')
    await flushPromises()
    const roleLabels = [...document.querySelectorAll<HTMLElement>('[role="option"]')].map(
      (option) => option.querySelector('.app-select__option-label')?.textContent?.trim(),
    )
    expect(roleLabels).toEqual(
      expect.arrayContaining([
        'All roles',
        'Administrator',
        'Guest',
        'Central Data Steward',
        'Data Custodian',
        'Data Engineer',
        'Application Domain Owner',
        'Application Owner',
      ]),
    )
    expect(roleLabels).toHaveLength(8)
    expect(wrapper.get('tbody').text()).toContain('Administrator')
    expect(wrapper.get('tbody').text()).toContain('Guest')
    await wrapper.get('[aria-label="Filter by role"]').trigger('click')
    wrapper.unmount()
  })

  it('searches users and filters by real role and owned-domain data', async () => {
    vi.stubGlobal(
      'fetch',
      vi
        .fn()
        .mockResolvedValueOnce(jsonResponse(managedUserPageFixture(users)))
        .mockResolvedValueOnce(jsonResponse(domains))
        .mockResolvedValueOnce(jsonResponse(managedUserPageFixture([users[1]], 1, 3)))
        .mockResolvedValueOnce(jsonResponse(managedUserPageFixture(users.slice(1), 2, 3)))
        .mockResolvedValueOnce(jsonResponse(managedUserPageFixture([], 0, 3)))
        .mockResolvedValueOnce(jsonResponse(managedUserPageFixture(users))),
    )
    const wrapper = mount(UsersOverview, { props: { currentUser: alice } })
    await flushPromises()

    expect(wrapper.get('h1').text()).toBe('Marketplace users')
    expect(wrapper.get('nav[aria-label="Breadcrumb"] a').attributes('href')).toBe('#discover')
    expect(wrapper.get('nav[aria-label="Breadcrumb"] [aria-current="page"]').text()).toBe('Users')
    expect(wrapper.findAll('tbody tr')).toHaveLength(3)
    expect(wrapper.get('caption').text()).toContain('marketplace roles')
    expect(wrapper.get('tbody').text()).toContain('Finance')
    expect(wrapper.get('tbody').text()).toContain('Risk')
    expect(wrapper.text()).not.toContain('Last active')
    expect(wrapper.text()).not.toContain('Add new user')

    await wrapper.get('#users-search').setValue('bob@example.com')
    await vi.waitFor(() => expect(wrapper.findAll('tbody tr')).toHaveLength(1))
    expect(wrapper.get('tbody').text()).toContain('Risk')

    await wrapper.get('#users-search').setValue('')
    await chooseSelectOption(wrapper, 'filter-by-role', 'Guest')
    await vi.waitFor(() => expect(wrapper.findAll('tbody tr')).toHaveLength(2))
    await chooseSelectOption(wrapper, 'filter-by-domain', 'Finance')
    await vi.waitFor(() =>
      expect(wrapper.get('.users-state h2').text()).toBe('No matching users found'),
    )
    expect(wrapper.get('.users-state h2').text()).toBe('No matching users found')
    await wrapper.get('.users-state .secondary-button').trigger('click')
    await vi.waitFor(() => expect(wrapper.findAll('tbody tr')).toHaveLength(3))
    expect(wrapper.findAll('tbody tr')).toHaveLength(3)
  })

  it('shows 25 users per page and resets to the first page when filtering', async () => {
    const manyUsers = Array.from({ length: 60 }, (_, index) => ({
      id: index + 1,
      username: `user${index + 1}`,
      firstname: 'User',
      lastname: `${index + 1}`,
      email: `user${index + 1}@example.com`,
      is_disabled: false,
      roles_and_responsibilities: [],
      role: 'guest' as const,
    }))
    vi.stubGlobal(
      'fetch',
      vi
        .fn()
        .mockResolvedValueOnce(jsonResponse(managedUserPageFixture(manyUsers.slice(0, 25), 60)))
        .mockResolvedValueOnce(jsonResponse([]))
        .mockResolvedValueOnce(
          jsonResponse(managedUserPageFixture(manyUsers.slice(50), 60, 60, 50)),
        )
        .mockResolvedValueOnce(
          jsonResponse(
            managedUserPageFixture(
              manyUsers.filter((user) => user.username.includes('user1')),
              11,
              60,
            ),
          ),
        ),
    )
    const wrapper = mount(UsersOverview, { props: { currentUser: { ...alice, id: 999 } } })
    await flushPromises()

    expect(wrapper.findAll('tbody tr')).toHaveLength(25)
    expect(wrapper.text()).toContain('Showing 1–25 of 60 users')
    await wrapper.get('[aria-label="Page 3"]').trigger('click')
    await flushPromises()
    expect(wrapper.findAll('tbody tr')).toHaveLength(10)
    expect(wrapper.get('tbody').text()).toContain('user51')
    expect(wrapper.text()).toContain('Showing 51–60 of 60 users')
    expect(vi.mocked(fetch).mock.calls.slice(-1)[0]?.[0]).toBe(
      '/api/admin/users?offset=50&limit=25',
    )

    await wrapper.get('#users-search').setValue('user1')
    await vi.waitFor(() => expect(wrapper.findAll('tbody tr')).toHaveLength(11))
    expect(wrapper.get('nav[aria-label="User pages"] [aria-current="page"]').text()).toBe('1')
    expect(wrapper.findAll('tbody tr')).toHaveLength(11)
  })

  it('keeps delete disabled for the current user and asks before deleting others', async () => {
    vi.stubGlobal(
      'fetch',
      vi
        .fn()
        .mockResolvedValueOnce(jsonResponse(managedUserPageFixture(users)))
        .mockResolvedValueOnce(jsonResponse(domains)),
    )
    const wrapper = mount(UsersOverview, { props: { currentUser: alice } })
    await flushPromises()

    expect((wrapper.get('[aria-label="Delete alice"]').element as HTMLButtonElement).disabled).toBe(
      true,
    )
    expect((wrapper.get('[aria-label="Delete bob"]').element as HTMLButtonElement).disabled).toBe(
      false,
    )
    const browserConfirm = vi.mocked(confirmAction)
    await wrapper.get('[aria-label="Delete bob"]').trigger('click')
    expect(browserConfirm).not.toHaveBeenCalled()
    expect(wrapper.get('dialog').element.open).toBe(true)
    expect(wrapper.get('dialog').text()).toContain('cannot be undone')
    expect(wrapper.get('dialog').text()).toContain('Disable user instead')
    await wrapper.get('dialog [autofocus]').trigger('click')
    expect(wrapper.get('dialog').element.open).toBe(false)
    expect(wrapper.findAll('tbody tr')).toHaveLength(3)
  })
})

describe('server directory page consistency', () => {
  it('ignores an older request after a newer directory search completes', async () => {
    // A slow earlier request must not replace the visitor's latest matching results.
    let resolveEarlier!: (response: Response) => void
    vi.stubGlobal(
      'fetch',
      vi
        .fn()
        .mockImplementationOnce(
          () =>
            new Promise<Response>((resolve) => {
              resolveEarlier = resolve
            }),
        )
        .mockResolvedValueOnce(jsonResponse([]))
        .mockResolvedValueOnce(jsonResponse(managedUserPageFixture([users[2]], 1, 3))),
    )
    const wrapper = mount(UsersOverview, { props: { currentUser: alice } })
    await wrapper.get('#users-search').setValue('carol')
    await vi.waitFor(() => expect(wrapper.findAll('tbody tr')).toHaveLength(1))
    resolveEarlier(jsonResponse(managedUserPageFixture(users)))
    await flushPromises()
    expect(wrapper.findAll('tbody tr')).toHaveLength(1)
    expect(wrapper.get('tbody').text()).toContain('carol')
    expect(vi.mocked(fetch).mock.calls.slice(-1)[0]?.[0]).toContain(
      'offset=0&limit=25&search=carol',
    )
    wrapper.unmount()
  })

  it('refills the preceding page after deleting the last row of the last page', async () => {
    // Removing the final record on page two must return to a real, fully counted first page.
    const manyUsers = Array.from({ length: 26 }, (_, index) => ({
      ...users[1],
      id: index + 1,
      username: `member${index + 1}`,
    }))
    const fetchMock = vi
      .fn()
      .mockResolvedValueOnce(jsonResponse(managedUserPageFixture(manyUsers.slice(0, 25), 26)))
      .mockResolvedValueOnce(jsonResponse([]))
      .mockResolvedValueOnce(jsonResponse(managedUserPageFixture(manyUsers.slice(25), 26, 26, 25)))
      .mockResolvedValueOnce(new Response(null, { status: 204 }))
      .mockResolvedValueOnce(jsonResponse(managedUserPageFixture([], 25, 25, 25)))
      .mockResolvedValueOnce(jsonResponse(managedUserPageFixture(manyUsers.slice(0, 25), 25)))
    vi.stubGlobal('fetch', fetchMock)
    const wrapper = mount(UsersOverview, { props: { currentUser: { ...alice, id: 999 } } })
    await flushPromises()
    await wrapper.get('[aria-label="Page 2"]').trigger('click')
    await flushPromises()
    await wrapper.get('[aria-label="Delete member26"]').trigger('click')
    await wrapper.get('.user-delete-dialog__delete').trigger('click')
    await flushPromises()
    expect(wrapper.findAll('tbody tr')).toHaveLength(25)
    expect(wrapper.text()).toContain('Showing 1–25 of 25 users')
    expect(fetchMock.mock.calls.slice(-1)[0]?.[0]).toBe('/api/admin/users?offset=0&limit=25')
    wrapper.unmount()
  })
})

// Each workflow starts with an independent explicit confirmation response.
vi.mock('../../composables/useActionConfirmation', () => ({ confirmAction: vi.fn() }))
beforeEach(() => vi.mocked(confirmAction).mockResolvedValue(true))

it('loads the read-only permission reference on demand and retains the directory when returning', async () => {
  // A role grant and conditional access must render as distinct, non-interactive cells.
  const fetcher = vi.fn().mockImplementation(async (url: string) => {
    if (url.startsWith('/api/domains?')) return jsonResponse(domains)
    if (url === '/api/authorization/permission-reference') {
      return jsonResponse({
        roles: [
          { id: 'guest', label: 'Guest', scope: 'platform' },
          { id: 'steward', label: 'Steward', scope: 'data_domain' },
        ],
        experiences: [
          {
            label: 'Business Terms',
            actions: [
              {
                name: 'can_read_business_term',
                label: 'Read terms',
                grants: ['steward'],
                conditions: { guest: 'Public glossary' },
                context: null,
              },
            ],
          },
        ],
      })
    }
    return jsonResponse(managedUserPageFixture(users))
  })
  vi.stubGlobal('fetch', fetcher)
  const wrapper = mount(UsersOverview, { props: { currentUser: alice } })
  await flushPromises()
  expect(fetcher).not.toHaveBeenCalledWith(
    '/api/authorization/permission-reference',
    expect.anything(),
  )
  await wrapper.get('#roles-permissions-tab').trigger('click')
  await flushPromises()
  const matrix = wrapper.get('#roles-permissions table')
  expect(matrix.text()).toContain('Public glossary')
  expect(matrix.text()).toContain('✓')
  expect(matrix.find('input, button').exists()).toBe(false)
  expect(wrapper.get('#roles-permissions-tab').attributes('aria-selected')).toBe('true')
  await wrapper.get('#users-directory-tab').trigger('click')
  expect(wrapper.get('#users-directory').text()).toContain('bob@example.com')
  expect(fetcher.mock.calls.filter(([url]) => url.startsWith('/api/admin/users'))).toHaveLength(1)
  wrapper.unmount()
})

it('shows technical responsibilities with their scopes and sends the selected technical role to the server', async () => {
  // Technical assignments supplement the platform badge and remain searchable across pages.
  const engineer = {
    ...users[1],
    technical_responsibilities: [
      {
        role: 'data_engineer' as const,
        role_label: 'Data Engineer',
        scope_id: 7,
        scope_name: 'Payments',
      },
      {
        role: 'application_owner' as const,
        role_label: 'Application Owner',
        scope_id: 8,
        scope_name: 'Payments warehouse',
      },
    ],
  }
  const fetcher = vi
    .fn()
    .mockImplementation(async (url: string) =>
      jsonResponse(url.startsWith('/api/domains?') ? domains : managedUserPageFixture([engineer])),
    )
  vi.stubGlobal('fetch', fetcher)
  const wrapper = mount(UsersOverview, { props: { currentUser: alice } })
  await flushPromises()
  expect(wrapper.get('[aria-label="Scoped responsibilities"]').text()).toContain('Data Engineer')
  expect(wrapper.get('[aria-label="Scoped responsibilities"]').text()).toContain(
    'Payments warehouse',
  )
  await chooseSelectOption(wrapper, 'filter-by-role', 'Data Engineer')
  await vi.waitFor(() =>
    expect(fetcher).toHaveBeenCalledWith(
      '/api/admin/users?offset=0&limit=25&technical_role=data_engineer',
      expect.anything(),
    ),
  )
  wrapper.unmount()
})

it('shows Data Product ownership only for current owners', async () => {
  // Current owners can open their product collection directly from the directory.
  vi.stubGlobal(
    'fetch',
    vi.fn(async (url: string) =>
      jsonResponse(
        url.startsWith('/api/domains?')
          ? domains
          : managedUserPageFixture([{ ...users[0], owned_data_product_count: 2 }, users[1]]),
      ),
    ),
  )
  const wrapper = mount(UsersOverview, { props: { currentUser: alice } })
  await flushPromises()
  expect(wrapper.findAll('[aria-label="Scoped responsibilities"]')).toHaveLength(1)
  expect(wrapper.get('[aria-label="Scoped responsibilities"]').text()).toContain(
    'Data Product Owner',
  )
  expect(wrapper.get(`a[href="#users/${users[0].id}/data-products"]`).text()).toBe(
    '2 Data Products',
  )
  wrapper.unmount()
})

it('shows catalog scan token grants beside the human reference', async () => {
  // Token operations belong in their own table and disappear when another experience is selected.
  const reference = {
    roles: [{ id: 'admin', label: 'Administrator', scope: 'platform' }],
    experiences: [
      {
        label: 'Business Terms',
        actions: [],
      },
      {
        label: 'Catalog Scans',
        actions: [
          {
            name: 'can_read_catalog_scans',
            label: 'Browse scans',
            grants: ['admin'],
            conditions: {},
            context: null,
          },
        ],
        application_actions: [
          {
            name: 'can_submit_catalog_scan',
            label: 'Queue a catalog scan',
            required_grants: ['catalog_scan_submit', 'catalog_scan_scope_read'],
            context: 'Requires an enabled external application token.',
          },
        ],
      },
    ],
  }
  vi.stubGlobal(
    'fetch',
    vi.fn(async (url: string) =>
      jsonResponse(
        url === '/api/authorization/permission-reference'
          ? reference
          : url.startsWith('/api/domains?')
            ? domains
            : managedUserPageFixture(users),
      ),
    ),
  )
  const wrapper = mount(UsersOverview, { props: { currentUser: alice } })
  await flushPromises()
  await wrapper.get('#roles-permissions-tab').trigger('click')
  await flushPromises()
  expect(wrapper.find('[aria-label="External application grant requirements"]').exists()).toBe(
    false,
  )
  await chooseSelectOption(wrapper, 'marketplace-experience', 'Catalog Scans')
  expect(wrapper.get('[aria-label="Catalog Scans permissions"]').text()).toContain('Browse scans')
  const grants = wrapper.get('[aria-label="External application grant requirements"]')
  expect(grants.findAll('code').map((code) => code.text())).toEqual([
    'catalog_scan_submit',
    'catalog_scan_scope_read',
  ])
  expect(grants.find('input, button').exists()).toBe(false)
  await chooseSelectOption(wrapper, 'marketplace-experience', 'Business Terms')
  expect(wrapper.find('[aria-label="External application grant requirements"]').exists()).toBe(
    false,
  )
  wrapper.unmount()
})

it('shows agent grant examples outside the human role matrix', async () => {
  // A scoped human condition and an explicit token grant render in their respective tables.
  const reference = {
    roles: [{ id: 'guest', label: 'Guest', scope: 'platform' }],
    experiences: [
      {
        label: 'External Agents and Applications',
        actions: [
          {
            name: 'can_review_record',
            label: 'Review a record',
            grants: [],
            conditions: { guest: 'Assigned approver' },
            context: null,
          },
        ],
        agent_roles: [
          {
            label: 'Reader',
            context: 'Read tools require a grant.',
            example_grants: ['data_management_search'],
          },
        ],
      },
    ],
  }
  vi.stubGlobal(
    'fetch',
    vi.fn(async (url: string) =>
      jsonResponse(
        url === '/api/authorization/permission-reference'
          ? reference
          : url.startsWith('/api/domains?')
            ? domains
            : managedUserPageFixture(users),
      ),
    ),
  )
  const wrapper = mount(UsersOverview, { props: { currentUser: alice } })
  await flushPromises()
  await wrapper.get('#roles-permissions-tab').trigger('click')
  await flushPromises()
  const matrix = wrapper.get('[aria-label="External Agents and Applications permissions"]')
  const agents = wrapper.get('[aria-label="External agent role and grant examples"]')
  expect(matrix.get('.permission-condition').text()).toBe('Assigned approver')
  expect(matrix.text()).not.toContain('Reader')
  expect(agents.get('code').text()).toBe('data_management_search')
  expect(agents.find('input, button').exists()).toBe(false)
  wrapper.unmount()
})
