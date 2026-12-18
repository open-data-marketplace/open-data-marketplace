import { resolveUnsavedDecision } from './composables/useUnsavedChanges'
import { directoryResponse } from './testUtils'
import { enableAutoUnmount, mount, shallowMount } from '@vue/test-utils'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { defineComponent, ref } from 'vue'
import App from './App.vue'
import WelcomePage from './components/application/WelcomePage.vue'
import AuthPage from './components/auth/AuthPage.vue'
import { getPublicConfiguration } from './services/applicationAccess'
import { request } from './services/auth'
import {
  chooseSelectOption,
  dataProductPageFixture,
  managedUserPageFixture,
  flushAsyncViews as flushPromises,
} from './testUtils'
import type { User } from './services/auth'
import { getEffectiveCapabilities } from './services/authorization'

// Provider modes have focused coverage; keep existing route fixtures independent.
vi.mock('./services/applicationAccess', async (importOriginal) => ({
  ...(await importOriginal<typeof import('./services/applicationAccess')>()),
  // Existing tests exercise the original private entry contract; public bootstrap has focused coverage.
  getPublicConfiguration: vi.fn(async () => ({
    access_mode: 'private',
    authentication_enabled: true,
    registration_enabled: true,
  })),
}))

vi.mock('./services/auth', async (importOriginal) => {
  const original = await importOriginal<typeof import('./services/auth')>()
  return {
    ...original,
    // Keep the legacy private-session fixture contract while public startup is tested separately.
    getOptionalSession: vi.fn(async () => {
      try {
        return await original.getCurrentUser()
      } catch (caught) {
        if (caught instanceof original.ApiError && caught.status === 401) return null
        throw caught
      }
    }),
    getAuthProviders: vi.fn(async () => ({ local: true, microsoft: false })),
    searchUserOwnerOptions: vi.fn(async () => ({
      items: [
        { id: 1, display_name: 'Alice Example', email: alice.email },
        { id: 2, display_name: 'bob', email: 'bob@example.test' },
      ],
      total: 2,
    })),
  }
})

vi.mock('./services/glossaries', async (importOriginal) => ({
  ...(await importOriginal<typeof import('./services/glossaries')>()),
  // Counts have dedicated service/component coverage and must not consume route fixtures.
  getGlossaryTermCount: vi.fn(async () => 0),
}))

// Activity has separate coverage; keep application route tests independent of background requests.
// Task counts have focused coverage in WelcomePage.test.ts; keep ordered fetch fixtures independent.
vi.mock('./services/myTasks', () => ({ getMyTaskCount: vi.fn(async () => 0) }))

vi.mock('./services/marketplaceActivities', () => ({
  listRecentMarketplaceActivities: vi.fn(async () => []),
}))
enableAutoUnmount(afterEach)

function jsonResponse(status: number, body?: unknown): Response {
  return new Response(body === undefined ? null : JSON.stringify(body), {
    status,
    headers: { 'Content-Type': 'application/json' },
  })
}

const alice = {
  id: 1,
  username: 'alice',
  firstname: 'Alice',
  lastname: 'Example',
  email: 'alice@example.com',
  is_disabled: false,
  roles_and_responsibilities: [],
  role: 'guest' as const,
}
const administrator = { ...alice, role: 'admin' as const }
const originalShowModal = Object.getOwnPropertyDescriptor(HTMLDialogElement.prototype, 'showModal')
const originalClose = Object.getOwnPropertyDescriptor(HTMLDialogElement.prototype, 'close')

function stubDomainEditorFetch(
  fetchMock: (input: RequestInfo | URL, init?: RequestInit) => Promise<Response>,
) {
  // Hierarchy has dedicated form coverage; isolate its lookup from owner/save request fixtures.
  vi.stubGlobal('fetch', (input: RequestInfo | URL, init?: RequestInit) => {
    const path = new URL(String(input), 'http://localhost').pathname
    // Sidebar metadata does not change the order of owner and save requests.
    if (path === '/api/admin/domain-statistics/10')
      return Promise.resolve(
        jsonResponse(200, { data_products: 0, business_terms: 0, use_cases: 0 }),
      )
    if (path === '/api/domains/10/stewards')
      return Promise.resolve(jsonResponse(200, { assignments: [] }))
    if (path === '/api/domains' && init?.method === 'GET')
      return Promise.resolve(jsonResponse(200, []))
    return fetchMock(input, init)
  })
}

// Domain responsibilities do not grant platform administration rights.
function userForRole(role: 'guest' | 'admin' | 'steward' | 'data_domain_owner'): User {
  if (role === 'guest' || role === 'admin') return { ...alice, role }
  return {
    ...alice,
    is_disabled: false,
    roles_and_responsibilities: [
      {
        id: 1,
        role,
        role_label: role,
        description: 'Finance governance',
        domain: { id: 10, name: 'Finance' },
      },
    ],
  }
}

describe('WelcomePage profile menu', () => {
  it.each(['guest', 'steward', 'data_domain_owner', 'admin'] as const)(
    'opens Use cases from the primary navigation for %s users',
    async (role) => {
      const originalUrl = window.location.href
      window.history.replaceState(null, '', '#discover')
      const wrapper = shallowMount(WelcomePage, { props: { user: userForRole(role) } })
      try {
        const links = wrapper.findAll('.more-panel section[aria-label="Marketplace"] strong')
        expect(links.map((link) => link.text())).toEqual([
          'Home',
          'Data products',
          'Use cases',
          'Data assets',
          'Glossaries',
        ])
        const item = wrapper.get('.primary-navigation a[href="#use-cases"]')
        expect(item.attributes('aria-disabled')).toBeUndefined()
        await item.trigger('click')
        expect(window.location.hash).toBe('#use-cases')
        expect(wrapper.findComponent({ name: 'UseCasesOverview' }).exists()).toBe(true)
      } finally {
        wrapper.unmount()
        window.history.replaceState(null, '', originalUrl)
      }
    },
  )

  it('changes and persists the appearance using the shared select', async () => {
    const wrapper = mount(WelcomePage, {
      props: { user: alice },
      global: { stubs: { MarketplaceHome: true } },
      attachTo: document.body,
    })
    try {
      expect(wrapper.get('#appearance').attributes('aria-label')).toBe('Appearance')
      await chooseSelectOption(wrapper, 'appearance', 'Dark')
      expect(document.documentElement.dataset.theme).toBe('dark')
      expect(localStorage.getItem('marketplace-appearance')).toBe('dark')
      await chooseSelectOption(wrapper, 'appearance', 'System')
      expect(document.documentElement.dataset.themePreference).toBe('system')
    } finally {
      wrapper.unmount()
    }
  })

  it.each(['guest', 'steward', 'data_domain_owner'] as const)(
    'hides management options for %s users',
    (role) => {
      const wrapper = shallowMount(WelcomePage, { props: { user: userForRole(role) } })
      expect(wrapper.find('nav[aria-label="Primary navigation"] a[href="#users"]').exists()).toBe(
        false,
      )
      expect(wrapper.find('.profile-panel a[href="#users"]').exists()).toBe(false)
      expect(wrapper.find('.profile-panel a[href="#admin/domains"]').exists()).toBe(false)
      expect(wrapper.get('.profile-panel a[href="#requests"]').text()).toBe('My requests')
      expect(wrapper.get('.profile-panel a[href="#products?mine=true"]').text()).toBe(
        'My data products',
      )
      expect(wrapper.get('.profile-panel .logout').text()).toBe('Log out')
      wrapper.unmount()
    },
  )

  it('lets administrators open user management and closes the dropdown', async () => {
    const originalUrl = window.location.href
    const wrapper = shallowMount(WelcomePage, { props: { user: { ...alice, role: 'admin' } } })
    try {
      expect(
        wrapper
          .findAll('.more-panel section[aria-label="Marketplace"] strong')
          .map((link) => link.text()),
      ).toEqual(['Home', 'Data products', 'Use cases', 'Data assets', 'Glossaries'])
      const menu = wrapper.get('details.profile-menu').element as HTMLDetailsElement
      menu.open = true
      const link = wrapper.get('.profile-panel a[href="#users"]')
      expect(link.text()).toBe('Manage users')
      await link.trigger('click')
      expect(window.location.hash).toBe('#users')
      expect(wrapper.findComponent({ name: 'UsersOverview' }).exists()).toBe(true)
      expect(menu.open).toBe(false)
      await wrapper.setProps({ user: { ...alice, role: 'guest' } })
      expect(wrapper.find('.profile-panel a[href="#users"]').exists()).toBe(false)
      expect(wrapper.findComponent({ name: 'UsersOverview' }).exists()).toBe(false)
      expect(wrapper.get('[role="alert"]').text()).toBe(
        'You do not have permission to access this page.',
      )
    } finally {
      wrapper.unmount()
      window.history.replaceState(null, '', originalUrl)
    }
  })

  it.each(['guest', 'steward', 'data_domain_owner'] as const)(
    'denies direct user-management access for %s users without fetching users',
    async (role) => {
      const originalUrl = window.location.href
      window.history.replaceState(null, '', '#users')
      const fetch = vi.fn()
      vi.stubGlobal('fetch', fetch)
      const wrapper = mount(WelcomePage, { props: { user: userForRole(role) } })
      try {
        await flushPromises()
        expect(wrapper.get('h1').text()).toBe('Access denied')
        expect(wrapper.get('[role="alert"]').text()).toBe(
          'You do not have permission to access this page.',
        )
        expect(wrapper.findComponent({ name: 'UsersOverview' }).exists()).toBe(false)
        expect(fetch).not.toHaveBeenCalled()
      } finally {
        wrapper.unmount()
        window.history.replaceState(null, '', originalUrl)
      }
    },
  )

  it('shows Manage domains below Manage users and opens the Domains page for administrators', async () => {
    const originalUrl = window.location.href
    const wrapper = shallowMount(WelcomePage, { props: { user: administrator } })
    try {
      expect(wrapper.findAll('.profile-panel a').map((link) => link.text())).toEqual([
        'My requests',
        'My tasks',
        'My issues',
        'My data products',
        'Manage users',
        'Manage domains',
        'Manage application domains',
        'Data Use Contracts',
        'Metadata Configuration',
        'Settings',
      ])
      expect(
        wrapper
          .get('.profile-panel a[href="#data-use-contracts"]')
          .getComponent({ name: 'EntityIcon' })
          .props('entityType'),
      ).toBe('data_use_contract')
      expect(
        wrapper
          .get(
            '.profile-panel a[href="#admin/technical-metadata/source-systems"] > [aria-hidden="true"]',
          )
          .attributes('aria-hidden'),
      ).toBe('true')
      expect(
        wrapper
          .get('.profile-panel a[href="#settings"] > [aria-hidden="true"]')
          .attributes('aria-hidden'),
      ).toBe('true')
      const menu = wrapper.get('details.profile-menu').element as HTMLDetailsElement
      menu.open = true
      await wrapper.get('.profile-panel a[href="#admin/domains"]').trigger('click')
      expect(window.location.hash).toBe('#admin/domains')
      expect(wrapper.findComponent({ name: 'DomainsOverview' }).exists()).toBe(true)
      expect(menu.open).toBe(false)
      await wrapper.setProps({ user: { ...alice, role: 'guest' } })
      expect(wrapper.find('.profile-panel a[href="#admin/domains"]').exists()).toBe(false)
      expect(wrapper.findComponent({ name: 'DomainsOverview' }).exists()).toBe(false)
      expect(wrapper.get('[role="alert"]').text()).toBe(
        'You do not have permission to access this page.',
      )
    } finally {
      wrapper.unmount()
      window.history.replaceState(null, '', originalUrl)
    }
  })

  it.each(['guest', 'steward', 'data_domain_owner'] as const)(
    'denies direct domain-management access for %s users without fetching domains',
    async (role) => {
      const originalUrl = window.location.href
      window.history.replaceState(null, '', '#admin/domains')
      const fetch = vi.fn()
      vi.stubGlobal('fetch', fetch)
      const wrapper = mount(WelcomePage, { props: { user: userForRole(role) } })
      try {
        await flushPromises()
        expect(wrapper.get('h1').text()).toBe('Access denied')
        expect(wrapper.get('[role="alert"]').text()).toBe(
          'You do not have permission to access this page.',
        )
        expect(wrapper.findComponent({ name: 'DomainsOverview' }).exists()).toBe(false)
        expect(fetch).not.toHaveBeenCalled()
      } finally {
        wrapper.unmount()
        window.history.replaceState(null, '', originalUrl)
      }
    },
  )

  it.each(['guest', 'steward', 'data_domain_owner', 'admin'] as const)(
    'opens read-only domain discovery from the main navigation for %s',
    async (role) => {
      const originalUrl = window.location.href
      const wrapper = shallowMount(WelcomePage, { props: { user: userForRole(role) } })
      try {
        await wrapper
          .get('nav[aria-label="Primary navigation"] a[href="#domains"]')
          .trigger('click')
        expect(window.location.hash).toBe('#domains')
        expect(wrapper.findComponent({ name: 'DomainsDiscovery' }).exists()).toBe(true)
        expect(wrapper.findComponent({ name: 'DomainsOverview' }).exists()).toBe(false)
        expect(wrapper.find('[role="alert"]').exists()).toBe(false)
        wrapper.findComponent({ name: 'DomainsDiscovery' }).vm.$emit('navigate', 'domains/7')
        await flushPromises()
        expect(window.location.hash).toBe('#domains/7')
        expect(
          wrapper.findComponent({ name: 'DomainConsumerDetail' }).attributes('domain-id'),
        ).toBe('7')
        expect(wrapper.findComponent({ name: 'DomainsOverview' }).exists()).toBe(false)
      } finally {
        wrapper.unmount()
        window.history.replaceState(null, '', originalUrl)
      }
    },
  )
})

beforeEach(() => {
  // Unmount every route and reset navigation so failed assertions cannot contaminate the next test.
  window.history.replaceState(null, '', '#discover')
})

afterEach(() => {
  // Restore dialog shims alongside fetch mocks so every test owns its browser environment.
  for (const [name, descriptor] of [
    ['showModal', originalShowModal],
    ['close', originalClose],
  ] as const) {
    if (descriptor) Object.defineProperty(HTMLDialogElement.prototype, name, descriptor)
    else Reflect.deleteProperty(HTMLDialogElement.prototype, name)
  }
  vi.unstubAllGlobals()
})

describe('App', () => {
  it('keeps Data products immediately after Home in the shared catalogue navigation', async () => {
    window.history.replaceState(null, '', '#discover')
    vi.stubGlobal('fetch', vi.fn().mockResolvedValueOnce(jsonResponse(200, alice)))
    const wrapper = mount(App)
    await flushPromises()

    // The workspace owns the sole content boundary and retains the keyboard skip destination.
    expect(wrapper.findAll('main')).toHaveLength(1)
    expect(wrapper.get('main').attributes('id')).toBe('main-content')
    expect(wrapper.get('.skip-link').attributes('href')).toBe('#main-content')
    const links = wrapper.findAll('nav[aria-label="Primary navigation"] [data-nav-id]')
    const homeIndex = links.findIndex((link) => link.attributes('href') === '#discover')
    expect(links[homeIndex + 1].get('strong').text()).toBe('Data products')
    expect(links[homeIndex + 1].attributes('href')).toBe('#products')
  })

  it('opens Data products and routes its create action to the create form', async () => {
    // Overview metadata is one bounded response; editor directories remain separate lookups.
    vi.stubGlobal(
      'fetch',
      vi.fn(async (input: RequestInfo | URL) => {
        const path = new URL(String(input), 'http://localhost').pathname
        if (path === '/api/auth/me') return jsonResponse(200, alice)
        if (path === '/api/data-products/discovery')
          return jsonResponse(200, dataProductPageFixture([]))
        return jsonResponse(200, [])
      }),
    )
    const wrapper = mount(App)
    await flushPromises()
    await wrapper.get('nav[aria-label="Primary navigation"] a[href="#products"]').trigger('click')
    await flushPromises()

    expect(wrapper.get('h1').text()).toBe('Data products')
    await wrapper.get('button.create-button').trigger('click')
    await flushPromises()
    expect(window.location.hash).toBe('#products/create')
    expect(wrapper.get('h1').text()).toBe('Create a data product')
  })

  it('opens mobile navigation and closes it when selecting a page', async () => {
    window.history.replaceState(null, '', '#discover')
    vi.stubGlobal(
      'fetch',
      vi
        .fn()
        .mockResolvedValueOnce(jsonResponse(200, alice))
        .mockImplementation(() => Promise.resolve(jsonResponse(200, []))),
    )
    const wrapper = mount(App)
    await flushPromises()
    const toggle = wrapper.get('button[aria-label="Toggle navigation"]')
    expect(toggle.attributes('aria-expanded')).toBe('false')
    await toggle.trigger('click')
    expect(toggle.attributes('aria-expanded')).toBe('true')
    expect(wrapper.get('nav').classes()).toContain('is-open')
    await wrapper.get('nav[aria-label="Primary navigation"] a[href="#domains"]').trigger('click')
    await flushPromises()
    expect(toggle.attributes('aria-expanded')).toBe('false')
    expect(wrapper.get('h1').text()).toBe('Data domains')
    expect(window.scrollTo).toHaveBeenCalledWith({ top: 0 })
  })

  it('creates a glossary with a selected domain and owner and refreshes the table', async () => {
    const capabilities = await getEffectiveCapabilities('glossary')
    vi.mocked(getEffectiveCapabilities).mockResolvedValue({
      ...capabilities,
      manage_ownership: true,
    })
    const domain = { id: 10, name: 'Finance', description: '', functional_owner_id: 1 }
    const bob = {
      ...alice,
      id: 2,
      username: 'bob',
      firstname: '',
      lastname: '',
      is_disabled: false,
      roles_and_responsibilities: [],
      email: '',
      role: 'guest',
    }
    const glossary = {
      id: 20,
      name: 'Finance terms',
      description: 'Shared vocabulary',
      domain_id: 10,
      glossary_owner_id: 2,
    }
    const fetchMock = vi
      .fn()
      .mockResolvedValueOnce(jsonResponse(200, { ...alice, role: 'admin' }))
      .mockResolvedValueOnce(jsonResponse(200, []))
      .mockResolvedValueOnce(jsonResponse(200, [domain]))
      .mockResolvedValueOnce(jsonResponse(200, [alice, bob]))
      .mockResolvedValueOnce(jsonResponse(200, []))
      .mockResolvedValueOnce(jsonResponse(201, glossary))
      .mockResolvedValueOnce(jsonResponse(200, [glossary]))
      .mockResolvedValueOnce(jsonResponse(200, [domain]))
      .mockResolvedValueOnce(jsonResponse(200, [alice, bob]))
    vi.stubGlobal('fetch', fetchMock)
    const wrapper = mount(App)
    await flushPromises()
    await wrapper.get('nav[aria-label="Primary navigation"] a[href="#glossary"]').trigger('click')
    await flushPromises()
    await wrapper.get('.glossaries-create-action').trigger('click')
    expect(wrapper.get('h1').text()).toBe('Create a new glossary')
    expect(wrapper.get('[role="status"]').text()).toBe('Loading domains, users and glossaries...')
    await flushPromises()
    await wrapper.get('#glossary-name').setValue('Finance terms')
    await wrapper.get('#glossary-description').setValue('Shared vocabulary')
    await chooseSelectOption(wrapper, 'glossary-domain', 'Finance')
    await chooseSelectOption(wrapper, 'glossary-owner', 'bob')
    await wrapper.get('form').trigger('submit')
    await flushPromises()
    expect(fetchMock).toHaveBeenNthCalledWith(
      6,
      '/api/glossaries',
      expect.objectContaining({
        method: 'POST',
        body: JSON.stringify({
          is_collection: false,
          name: 'Finance terms',
          description: 'Shared vocabulary',
          domain_id: 10,
          glossary_owner_id: 2,
          glossary_parent_id: null,
          status: 'public',
          allow_incoming_cross_glossary_relationships: false,
          allow_outgoing_cross_glossary_relationships: false,
        }),
      }),
    )
    expect(wrapper.get('h1').text()).toBe('Business glossaries at your organization')
    expect(wrapper.get('tbody').text()).toContain('Finance terms')
  })

  it('defaults glossary ownership to the guest and cancels without saving', async () => {
    const fetchMock = vi
      .fn()
      .mockResolvedValueOnce(jsonResponse(200, alice))
      .mockResolvedValueOnce(jsonResponse(200, []))
      .mockResolvedValueOnce(jsonResponse(200, [{ id: 10, name: 'Finance' }]))
      .mockResolvedValueOnce(jsonResponse(200, [alice, { id: 2, username: 'bob' }]))
      .mockResolvedValueOnce(jsonResponse(200, []))
    vi.stubGlobal('fetch', fetchMock)
    const wrapper = mount(App)
    await flushPromises()
    await wrapper.get('nav[aria-label="Primary navigation"] a[href="#glossary"]').trigger('click')
    await flushPromises()
    await wrapper.get('.glossaries-create-action').trigger('click')
    await flushPromises()
    expect(wrapper.get('#glossary-owner .app-select__value').text()).toBe('alice')
    expect(wrapper.get('#glossary-owner').attributes('disabled')).toBeDefined()
    await wrapper.get('.glossary-form-actions .secondary-button').trigger('click')
    expect(wrapper.text()).toContain('No glossaries have been created')
    expect(fetchMock).toHaveBeenCalledTimes(5)
  })

  it('blocks glossary creation when no domains exist', async () => {
    const fetchMock = vi
      .fn()
      .mockResolvedValueOnce(jsonResponse(200, alice))
      .mockResolvedValueOnce(jsonResponse(200, []))
      .mockResolvedValueOnce(jsonResponse(200, []))
      .mockResolvedValueOnce(jsonResponse(200, [alice]))
      .mockResolvedValueOnce(jsonResponse(200, []))
    vi.stubGlobal('fetch', fetchMock)
    const wrapper = mount(App)
    await flushPromises()
    await wrapper.get('nav[aria-label="Primary navigation"] a[href="#glossary"]').trigger('click')
    await flushPromises()
    await wrapper.get('.glossaries-create-action').trigger('click')
    await flushPromises()
    await wrapper.get('#glossary-name').setValue('Terms')
    expect(wrapper.text()).toContain('No domains exist.')
    expect((wrapper.get('button[type="submit"]').element as HTMLButtonElement).disabled).toBe(true)
    await wrapper.get('form').trigger('submit')
    expect(fetchMock).toHaveBeenCalledTimes(5)
  })

  it('retries glossary choices and preserves the form after a failed create request', async () => {
    const domain = { id: 10, name: 'Finance' }
    vi.stubGlobal(
      'fetch',
      vi
        .fn()
        .mockResolvedValueOnce(jsonResponse(200, alice))
        .mockResolvedValueOnce(jsonResponse(200, []))
        .mockResolvedValueOnce(jsonResponse(500, { detail: 'Domains unavailable' }))
        .mockResolvedValueOnce(jsonResponse(200, [alice]))
        .mockResolvedValueOnce(jsonResponse(200, []))
        .mockResolvedValueOnce(jsonResponse(200, [domain]))
        .mockResolvedValueOnce(jsonResponse(200, [alice]))
        .mockResolvedValueOnce(jsonResponse(200, []))
        .mockResolvedValueOnce(jsonResponse(409, { detail: 'Glossary could not be saved' })),
    )
    const wrapper = mount(App)
    await flushPromises()
    await wrapper.get('nav[aria-label="Primary navigation"] a[href="#glossary"]').trigger('click')
    await flushPromises()
    await wrapper.get('.glossaries-create-action').trigger('click')
    await flushPromises()
    expect(wrapper.get('[role="alert"]').text()).toBe('Domains unavailable')
    await wrapper.get('.glossary-form-message button').trigger('click')
    await flushPromises()
    await wrapper.get('#glossary-name').setValue('Keep these terms')
    await chooseSelectOption(wrapper, 'glossary-domain', 'Finance')
    await wrapper.get('form').trigger('submit')
    await flushPromises()
    expect(wrapper.get('[role="alert"]').text()).toBe('Glossary could not be saved')
    expect((wrapper.get('#glossary-name').element as HTMLInputElement).value).toBe(
      'Keep these terms',
    )
  })

  it('opens the Glossary overview and returns home', async () => {
    const fetchMock = vi
      .fn()
      .mockResolvedValueOnce(jsonResponse(200, alice))
      .mockResolvedValueOnce(jsonResponse(200, []))
    vi.stubGlobal('fetch', fetchMock)
    const wrapper = mount(App)
    await flushPromises()
    await wrapper.get('nav[aria-label="Primary navigation"] a[href="#glossary"]').trigger('click')
    await flushPromises()
    expect(wrapper.get('h1').text()).toBe('Business glossaries at your organization')
    expect(wrapper.text()).toContain('No glossaries have been created')
    expect(
      wrapper
        .get('nav[aria-label="Primary navigation"] a[href="#glossary"]')
        .attributes('aria-current'),
    ).toBe('page')
    expect(fetchMock).toHaveBeenLastCalledWith(
      '/api/glossaries?offset=0&limit=100&scope=terms',
      expect.objectContaining({ method: 'GET' }),
    )
    await wrapper.get('nav[aria-label="Primary navigation"] a[href="#discover"]').trigger('click')
    await flushPromises()
    expect(wrapper.get('h1').text()).toBe('Discover trusted data')
  })

  it('opens a glossary detail page when its name is selected', async () => {
    const glossary = {
      id: 20,
      name: 'Customer glossary',
      description: 'Customer vocabulary',
      domain_id: 10,
      glossary_owner_id: 1,
      status: 'public',
    }
    const domain = { id: 10, name: 'Finance', description: 'Finance data', functional_owner_id: 1 }
    const term = {
      id: 30,
      glossary_id: 20,
      name: 'Customer',
      definition: 'A person or organisation that holds a company product.',
      business_term_owner_id: 1,
      status: 'published',
    }
    const fetchMock = vi
      .fn()
      .mockResolvedValueOnce(jsonResponse(200, alice))
      .mockResolvedValueOnce(jsonResponse(200, [glossary]))
      .mockResolvedValueOnce(jsonResponse(200, [domain]))
      .mockResolvedValueOnce(jsonResponse(200, [alice]))
      .mockResolvedValueOnce(jsonResponse(200, glossary))
      .mockResolvedValueOnce(jsonResponse(200, [domain]))
      .mockResolvedValueOnce(jsonResponse(200, [alice]))
      .mockResolvedValueOnce(jsonResponse(200, [term]))
      .mockResolvedValueOnce(jsonResponse(200, [glossary]))
    vi.stubGlobal('fetch', (url: string, init: RequestInit) =>
      url === '/api/marketplace-activities/recent'
        ? Promise.resolve(jsonResponse(200, []))
        : fetchMock(url, init),
    )
    const wrapper = mount(App)
    await flushPromises()
    await wrapper.get('nav[aria-label="Primary navigation"] a[href="#glossary"]').trigger('click')
    await flushPromises()
    await wrapper.get('tbody a[href="#glossary/20"]').trigger('click')
    await flushPromises()

    expect(window.location.hash).toBe('#glossary/20')
    expect(wrapper.get('h1').text()).toBe('Customer glossary')
    expect(wrapper.get('.term-name').text()).toBe('Customer')
    expect(wrapper.get('.term-definition').text()).toBe(term.definition)
    await wrapper.get('.glossary-detail-hero .actions-trigger').trigger('click')
    await flushPromises()
    expect(wrapper.find('[aria-label="Edit Customer glossary"]').exists()).toBe(true)
    await wrapper.get('[data-action-scope="collection"] .actions-trigger').trigger('click')
    await wrapper.get('[role="menuitem"]:has(.lucide-plus)').trigger('click')
    await flushPromises()

    expect(window.location.hash).toBe('#glossary/20/business-terms/create')
    expect(wrapper.get('h1').text()).toBe('Create business term')
    expect(wrapper.get('#business-term-glossary').text()).toContain('Customer glossary')
  })

  it('opens a business term detail page from its client route', async () => {
    const originalUrl = window.location.href
    window.history.replaceState(null, '', '#business-terms/30')
    const term = {
      id: 30,
      glossary_id: 20,
      name: 'Customer',
      definition: 'A person or organisation that holds a company product.',
      business_term_owner_id: 1,
      status: 'published',
    }
    const glossary = {
      id: 20,
      name: 'Customer glossary',
      description: 'Customer vocabulary',
      domain_id: 10,
      glossary_owner_id: 1,
      status: 'public',
    }
    const fetchMock = vi.fn(async (input: RequestInfo | URL) => {
      const path = String(input)
      if (path === '/api/auth/me') return jsonResponse(200, alice)
      if (path === '/api/business-terms/30') return jsonResponse(200, term)
      if (path === '/api/glossaries/20') return jsonResponse(200, glossary)
      const directory = directoryResponse(path, [alice])
      if (directory) return directory
      throw new Error(`Unexpected request: ${path}`)
    })
    vi.stubGlobal('fetch', fetchMock)
    const wrapper = mount(App)
    try {
      await flushPromises()
      expect(wrapper.get('h1').text()).toBe('Customer')
      expect(wrapper.get('.business-term-definition').text()).toContain(term.definition)
      expect(wrapper.get('a[href="#users/1"]').text()).toContain('Alice Example')
      expect(fetchMock).toHaveBeenCalledWith(
        '/api/business-terms/30',
        expect.objectContaining({ method: 'GET' }),
      )
    } finally {
      wrapper.unmount()
      window.history.replaceState(null, '', originalUrl)
    }
  })

  it('lists all glossaries with domain names and owner usernames', async () => {
    const firstPage = Array.from({ length: 100 }, (_, index) => ({
      id: index + 1,
      name: `Glossary ${index + 1}`,
      description: 'Vocabulary',
      domain_id: 10,
      glossary_owner_id: 1,
    }))
    const fetchMock = vi
      .fn()
      .mockResolvedValueOnce(jsonResponse(200, alice))
      .mockResolvedValueOnce(jsonResponse(200, firstPage))
      .mockResolvedValueOnce(
        jsonResponse(200, [
          {
            id: 101,
            name: 'Last glossary',
            description: 'Last definition',
            domain_id: 10,
            glossary_owner_id: 1,
          },
        ]),
      )
      .mockResolvedValueOnce(
        jsonResponse(200, [{ id: 10, name: 'Finance', description: '', functional_owner_id: 1 }]),
      )
      .mockResolvedValueOnce(jsonResponse(200, [alice]))
    vi.stubGlobal('fetch', fetchMock)
    const wrapper = mount(App)
    await flushPromises()
    await wrapper.get('.primary-navigation a[href="#glossary"]').trigger('click')
    await flushPromises()
    expect(fetchMock).toHaveBeenNthCalledWith(
      3,
      '/api/glossaries?offset=100&limit=100&scope=terms',
      expect.objectContaining({ method: 'GET' }),
    )
    const rows = wrapper.findAll('tbody tr')
    expect(rows).toHaveLength(10)
    const lastPage = wrapper
      .findAll('nav[aria-label="Glossary pages"] button')
      .find((button) => button.text() === '11')!
    await lastPage.trigger('click')
    await flushPromises()
    expect(wrapper.findAll('tbody tr')).toHaveLength(1)
    expect(wrapper.get('tbody').text()).toContain('Last glossary')
    expect(wrapper.get('tbody').text()).toContain('Last definition')
    expect(wrapper.get('tbody').text()).toContain('Finance')
    expect(wrapper.get('tbody .user-link').text()).toContain('Alice Example')
    expect(wrapper.find('.welcome').exists()).toBe(false)
  })

  it('retries a failed glossary request', async () => {
    vi.stubGlobal(
      'fetch',
      vi
        .fn()
        .mockResolvedValueOnce(jsonResponse(200, alice))
        .mockResolvedValueOnce(jsonResponse(500, { detail: 'Glossaries unavailable' }))
        .mockResolvedValueOnce(jsonResponse(200, [])),
    )
    const wrapper = mount(App)
    await flushPromises()
    await wrapper.get('.primary-navigation a[href="#glossary"]').trigger('click')
    await flushPromises()
    expect(wrapper.get('[role="alert"]').text()).toBe(
      'Glossaries could not be loaded. Please try again.',
    )
    expect(wrapper.text()).not.toContain('No glossaries have been created')
    await wrapper.get('[aria-label="Retry loading glossaries"]').trigger('click')
    await flushPromises()
    expect(wrapper.text()).toContain('No glossaries have been created')
  })

  it('opens a domain landing page from its discovery card and returns home', async () => {
    // Route fixtures by resource so independent metadata requests cannot consume another response.
    const domain = {
      id: 10,
      name: 'Finance',
      description: 'Financial data',
      functional_owner_id: 1,
    }
    const records: Record<string, unknown> = {
      '/api/auth/me': alice,
      '/api/domains': [domain],
      '/api/domains/10': domain,
      '/api/domains/10/stewards': {
        domain_owner: null,
        assignments: [],
        permissions: { can_manage_stewards: false },
      },
      '/api/data-products/discovery': dataProductPageFixture([]),
      '/api/use-cases': [],
      '/api/glossaries': [],
      '/api/business-terms': [],
    }
    const fetchMock = vi.fn(async (input: RequestInfo | URL) => {
      const path = new URL(String(input), 'http://localhost').pathname
      if (!(path in records)) throw new Error(`Unexpected request: ${path}`)
      return jsonResponse(200, records[path])
    })
    vi.stubGlobal('fetch', fetchMock)
    const wrapper = mount(App)
    await flushPromises()
    await wrapper.get('.primary-navigation a[href="#domains"]').trigger('click')
    await flushPromises()
    await wrapper.get('a[aria-label="Explore Finance"]').trigger('click')
    await flushPromises()
    expect(window.location.hash).toBe('#domains/10')
    expect(wrapper.get('h1').text()).toBe('Finance')
    expect(wrapper.text()).toContain('Financial data')
    await wrapper.get('.primary-navigation a[href="#discover"]').trigger('click')
    expect(wrapper.get('h1').text()).toBe('Discover trusted data')
  })

  it.each(['network', 'server'] as const)(
    'shows retry instead of sign-in after a %s session-check failure',
    async (failure) => {
      // An unavailable identity service must not be mistaken for an invalid session.
      const fetch = vi.fn().mockResolvedValue(jsonResponse(200, alice))
      if (failure === 'network') fetch.mockRejectedValueOnce(new TypeError('Failed to fetch'))
      else fetch.mockResolvedValueOnce(jsonResponse(503, { detail: 'Unavailable' }))
      vi.stubGlobal('fetch', fetch)
      const wrapper = mount(App)
      await flushPromises()
      expect(wrapper.get('h1').text()).toBe('Marketplace unavailable')
      expect(wrapper.findComponent(AuthPage).exists()).toBe(false)
      await wrapper.get('button').trigger('click')
      await flushPromises()
      expect(wrapper.get('h1').text()).toBe('Discover trusted data')
      expect(wrapper.find('.session-unavailable').exists()).toBe(false)
    },
  )

  it('preserves the intended destination when signing in from a deep link', async () => {
    // Authentication must not reset a bookmarked detail/editor/search URL to the landing page.
    window.history.replaceState(null, '', '#search?q=customer&type=data-products&page=2')
    const originalUrl = window.location.href
    vi.stubGlobal(
      'fetch',
      vi.fn().mockResolvedValueOnce(jsonResponse(401)).mockResolvedValue(jsonResponse(200, alice)),
    )
    const wrapper = mount(App, { global: { stubs: { WelcomePage: true } } })
    await flushPromises()
    await wrapper.get('#username').setValue('alice')
    await wrapper.get('#password').setValue('secret')
    await wrapper.get('form').trigger('submit')
    await flushPromises()
    expect(window.location.href).toBe(originalUrl)
    expect(wrapper.findComponent(AuthPage).exists()).toBe(false)
  })

  it.each(['same', 'different'] as const)(
    'resumes with the %s account after an expired session',
    async (account) => {
      // Keep same-account drafts in memory, but never transfer them to a different account.
      HTMLDialogElement.prototype.showModal = function () {
        this.setAttribute('open', '')
      }
      let mounts = 0
      const DraftPage = defineComponent({
        setup() {
          // This draft stands in for an editor's local form state.
          mounts++
          return { draft: ref('') }
        },
        template:
          '<section data-draft-page><label for="test-draft">Definition</label><textarea id="test-draft" v-model="draft" /></section>',
      })
      const signedInUser = account === 'same' ? alice : { ...alice, id: 2, username: 'bob' }
      let loginAttempts = 0
      const fetch = vi.fn(async (input: RequestInfo | URL) => {
        const path = String(input)
        if (path === '/api/auth/me') return jsonResponse(200, alice)
        if (path === '/api/auth/login') {
          loginAttempts++
          return loginAttempts === 1
            ? jsonResponse(401, { detail: 'Invalid credentials' })
            : jsonResponse(200, signedInUser)
        }
        return jsonResponse(401, { detail: 'Not authenticated' })
      })
      vi.stubGlobal('fetch', fetch)
      window.history.replaceState(null, '', '#products/30/edit')
      const originalUrl = window.location.href
      const wrapper = mount(App, {
        attachTo: document.body,
        global: { stubs: { WelcomePage: DraftPage } },
      })
      await flushPromises()
      const originalDraft = wrapper.get<HTMLTextAreaElement>('#test-draft')
      await originalDraft.setValue('Unsaved definition')
      originalDraft.element.focus()
      await expect(
        request('/protected', 'PUT', { definition: 'Unsaved definition' }),
      ).rejects.toThrow()
      await flushPromises()
      expect(originalDraft.isVisible()).toBe(false)
      const auth = wrapper.getComponent(AuthPage)
      expect(wrapper.get('.session-recovery').attributes('open')).toBe('')
      await wrapper.get('.session-recovery').trigger('cancel')
      expect(wrapper.get('.session-recovery').attributes('open')).toBe('')
      expect(auth.get('h1').text()).toBe('Sign in again')
      expect(document.activeElement).toBe(auth.get('#username').element)
      await auth.get('#username').setValue(signedInUser.username)
      await auth.get('#password').setValue('wrong')
      await auth.get('form').trigger('submit')
      await flushPromises()
      expect(auth.text()).toContain('Invalid credentials')
      expect(originalDraft.element.value).toBe('Unsaved definition')
      await auth.get('#password').setValue('correct')
      await auth.get('form').trigger('submit')
      await flushPromises()
      expect(wrapper.findComponent(AuthPage).exists()).toBe(false)
      expect(wrapper.get('#test-draft').isVisible()).toBe(true)
      expect(wrapper.get<HTMLTextAreaElement>('#test-draft').element.value).toBe(
        account === 'same' ? 'Unsaved definition' : '',
      )
      expect(mounts).toBe(account === 'same' ? 1 : 2)
      if (account === 'same') expect(document.activeElement).toBe(originalDraft.element)
      expect(window.location.href).toBe(originalUrl)
      expect(fetch.mock.calls.filter(([input]) => String(input) === '/api/protected')).toHaveLength(
        1,
      )
    },
  )

  it('shows the login page when there is no session', async () => {
    vi.stubGlobal(
      'fetch',
      vi.fn().mockResolvedValue(jsonResponse(401, { detail: 'Not authenticated' })),
    )

    const wrapper = mount(App)
    await flushPromises()

    expect(wrapper.get('h1').text()).toBe('Welcome to Open Data Marketplace')
    expect(wrapper.find('aside').exists()).toBe(false)
  })

  it('welcomes a restored session by username', async () => {
    vi.stubGlobal('fetch', vi.fn().mockResolvedValue(jsonResponse(200, alice)))

    const wrapper = mount(App)
    await flushPromises()

    expect(wrapper.get('h1').text()).toBe('Discover trusted data')
    expect(wrapper.get('.profile-menu summary').attributes('aria-label')).toBe("alice's profile")
    expect(wrapper.get('.primary-navigation').text()).toContain('Data assets')
    expect(wrapper.get('.profile-panel .logout').text()).toBe('Log out')
    expect(wrapper.find('.welcome .logout').exists()).toBe(false)
  })

  it('logs in and shows the welcome page', async () => {
    const fetchMock = vi
      .fn()
      .mockResolvedValueOnce(jsonResponse(401, { detail: 'Not authenticated' }))
      .mockResolvedValueOnce(jsonResponse(200, alice))
    vi.stubGlobal('fetch', fetchMock)

    const wrapper = mount(App)
    await flushPromises()
    await wrapper.get('#username').setValue('alice')
    await wrapper.get('#password').setValue('secret')
    await wrapper.get('form').trigger('submit')
    await flushPromises()

    expect(fetchMock).toHaveBeenLastCalledWith(
      '/api/auth/login',
      expect.objectContaining({ method: 'POST' }),
    )
    expect(wrapper.get('h1').text()).toBe('Discover trusted data')
    expect(wrapper.find('#username').exists()).toBe(false)
  })

  it('registers with matching passwords and shows the welcome page', async () => {
    const fetchMock = vi
      .fn()
      .mockResolvedValueOnce(jsonResponse(401, { detail: 'Not authenticated' }))
      .mockResolvedValueOnce(jsonResponse(201, alice))
    vi.stubGlobal('fetch', fetchMock)

    const wrapper = mount(App)
    await flushPromises()
    await wrapper.get('button.link').trigger('click')
    expect(wrapper.find('#edit-domain').exists()).toBe(false)
    await wrapper.get('#firstname').setValue('Alice')
    await wrapper.get('#lastname').setValue('Example')
    await wrapper.get('#username').setValue('alice')
    await wrapper.get('#email').setValue('not-an-email')
    await wrapper.get('#password').setValue('a')
    await wrapper.get('#password-confirmation').setValue('a')
    await wrapper.get('form').trigger('submit')
    await flushPromises()

    const [, init] = fetchMock.mock.lastCall as [string, RequestInit]
    expect(JSON.parse(init.body as string)).toEqual({
      username: 'alice',
      firstname: 'Alice',
      lastname: 'Example',
      email: 'not-an-email',
      password: 'a',
      password_confirmation: 'a',
    })
    expect(wrapper.get('h1').text()).toBe('Discover trusted data')
    expect(wrapper.find('#username').exists()).toBe(false)
  })

  it('opens the existing registration form from the protected-route landing page', async () => {
    vi.mocked(getPublicConfiguration).mockResolvedValueOnce({
      access_mode: 'public',
      authentication_enabled: true,
      registration_enabled: true,
    })
    vi.stubGlobal(
      'fetch',
      vi.fn().mockResolvedValue(jsonResponse(401, { detail: 'Not authenticated' })),
    )
    window.history.replaceState(null, '', '#my-tasks')

    const wrapper = mount(App)
    await flushPromises()
    expect(wrapper.get('h1').text()).toBe('Sign in to continue')

    await wrapper.get('.authentication-required__register button').trigger('click')
    await flushPromises()

    expect(wrapper.get('#auth-title').text()).toBe('Create an account')
  })

  it('blocks registration when passwords differ', async () => {
    const fetchMock = vi.fn().mockResolvedValue(jsonResponse(401, { detail: 'Not authenticated' }))
    vi.stubGlobal('fetch', fetchMock)

    const wrapper = mount(App)
    await flushPromises()
    await wrapper.get('button.link').trigger('click')
    await wrapper.get('#username').setValue('alice')
    await wrapper.get('#password').setValue('secret')
    await wrapper.get('#password-confirmation').setValue('other')
    await wrapper.get('form').trigger('submit')
    await flushPromises()

    expect(fetchMock).toHaveBeenCalledTimes(1)
    expect(wrapper.get('[role="alert"]').text()).toBe('Passwords do not match.')
  })

  it('shows the server error for invalid credentials', async () => {
    vi.stubGlobal(
      'fetch',
      vi
        .fn()
        .mockResolvedValueOnce(jsonResponse(401, { detail: 'Not authenticated' }))
        .mockResolvedValueOnce(jsonResponse(401, { detail: 'Invalid username or password' })),
    )

    const wrapper = mount(App)
    await flushPromises()
    await wrapper.get('#username').setValue('alice')
    await wrapper.get('#password').setValue('wrong')
    await wrapper.get('form').trigger('submit')
    await flushPromises()

    expect(wrapper.get('[role="alert"]').text()).toBe('Invalid username or password')
  })

  it('toggles password visibility without changing the submitted value', async () => {
    vi.stubGlobal(
      'fetch',
      vi.fn().mockResolvedValue(jsonResponse(401, { detail: 'Not authenticated' })),
    )
    const wrapper = mount(App)
    await flushPromises()
    await wrapper.get('#password').setValue('secret')

    await wrapper.get('[aria-label="Show password"]').trigger('click')
    expect((wrapper.get('#password').element as HTMLInputElement).type).toBe('text')
    expect((wrapper.get('#password').element as HTMLInputElement).value).toBe('secret')

    await wrapper.get('[aria-label="Hide password"]').trigger('click')
    expect((wrapper.get('#password').element as HTMLInputElement).type).toBe('password')
  })

  // Failed requests must preserve the signed-in screen and offer a successful retry.
  it.each(['network', 'server'] as const)(
    'keeps the session visible after a %s logout failure and retries',
    async (failure) => {
      let logoutAttempts = 0
      vi.stubGlobal(
        'fetch',
        vi.fn(async (input: RequestInfo | URL) => {
          if (String(input) === '/api/auth/logout') {
            logoutAttempts += 1
            if (logoutAttempts === 1) {
              if (failure === 'network') throw new TypeError('Failed to fetch')
              return jsonResponse(503, { detail: 'Unavailable' })
            }
            return jsonResponse(204)
          }
          return jsonResponse(200, alice)
        }),
      )
      const wrapper = mount(App)
      await flushPromises()
      await wrapper.get('.profile-panel .logout').trigger('click')
      await flushPromises()

      expect(wrapper.findComponent(WelcomePage).exists()).toBe(true)
      expect(wrapper.find('#password').exists()).toBe(false)
      expect(wrapper.get('#logout-error').attributes('role')).toBe('alert')
      expect(wrapper.get('#logout-error').text()).toContain('Logout could not be confirmed')
      expect(wrapper.get('.logout').text()).toBe('Retry logout')
      expect(wrapper.get('.logout').attributes('aria-describedby')).toBe('logout-error')
      await wrapper.get('.logout').trigger('click')
      await flushPromises()

      expect(logoutAttempts).toBe(2)
      expect(wrapper.find('#logout-error').exists()).toBe(false)
      expect(wrapper.get('h1').text()).toBe('Welcome to Open Data Marketplace')
    },
  )

  // A pending logout should not send duplicate requests or imply early success.
  it('disables logout while awaiting the server confirmation', async () => {
    let finishLogout!: (response: Response) => void
    const pendingLogout = new Promise<Response>((resolve) => {
      finishLogout = resolve
    })
    const fetchMock = vi.fn(async (input: RequestInfo | URL) =>
      String(input) === '/api/auth/logout' ? pendingLogout : jsonResponse(200, alice),
    )
    vi.stubGlobal('fetch', fetchMock)
    const wrapper = mount(App)
    await flushPromises()
    await wrapper.get('.logout').trigger('click')
    expect(wrapper.get('.logout').text()).toBe('Logging out…')
    expect(wrapper.get('.logout').attributes('disabled')).toBeDefined()
    wrapper.getComponent(WelcomePage).vm.$emit('logout')
    await flushPromises()
    expect(
      fetchMock.mock.calls.filter(([input]) => String(input) === '/api/auth/logout'),
    ).toHaveLength(1)
    expect(wrapper.findComponent(WelcomePage).exists()).toBe(true)
    finishLogout(jsonResponse(204))
    await flushPromises()
    expect(wrapper.get('h1').text()).toBe('Welcome to Open Data Marketplace')
  })

  it('logs out back to the login page', async () => {
    vi.stubGlobal(
      'fetch',
      vi
        .fn()
        .mockResolvedValueOnce(jsonResponse(200, alice))
        .mockResolvedValueOnce(jsonResponse(204)),
    )

    const wrapper = mount(App)
    await flushPromises()
    await wrapper.get('.profile-panel .logout').trigger('click')
    await flushPromises()

    expect(wrapper.get('h1').text()).toBe('Welcome to Open Data Marketplace')
  })

  it('opens the users overview and returns home', async () => {
    window.history.replaceState(null, '', '#users')
    const fetchMock = vi
      .fn()
      .mockResolvedValueOnce(jsonResponse(200, administrator))
      .mockResolvedValueOnce(
        jsonResponse(
          200,
          managedUserPageFixture([
            administrator,
            {
              ...alice,
              id: 2,
              username: 'bob',
              firstname: '',
              lastname: '',
              is_disabled: false,
              roles_and_responsibilities: [],
              email: 'bob@example.com',
              role: 'guest',
            },
          ]),
        ),
      )
      .mockResolvedValueOnce(jsonResponse(200, []))
    vi.stubGlobal('fetch', fetchMock)
    const wrapper = mount(App)
    await flushPromises()
    await flushPromises()

    expect(fetchMock).toHaveBeenNthCalledWith(
      2,
      '/api/admin/users?offset=0&limit=25',
      expect.objectContaining({ method: 'GET' }),
    )
    expect(wrapper.get('h1').text()).toBe('Marketplace users')
    expect(wrapper.find('.welcome').exists()).toBe(false)
    expect(wrapper.findAll('tbody tr')).toHaveLength(2)
    expect(wrapper.get('table').text()).toContain('bob@example.com')
    await wrapper.get('nav[aria-label="Primary navigation"] a[href="#discover"]').trigger('click')
    await flushPromises()
    expect(wrapper.get('h1').text()).toBe('Discover trusted data')
  })

  it('shows an empty users overview', async () => {
    window.history.replaceState(null, '', '#users')
    vi.stubGlobal(
      'fetch',
      vi
        .fn()
        .mockResolvedValueOnce(jsonResponse(200, administrator))
        .mockResolvedValueOnce(jsonResponse(200, managedUserPageFixture([])))
        .mockResolvedValueOnce(jsonResponse(200, [])),
    )
    const wrapper = mount(App)
    await flushPromises()
    await flushPromises()
    expect(wrapper.text()).toContain('No users have been added')
  })

  it('allows retrying a failed users request', async () => {
    window.history.replaceState(null, '', '#users')
    vi.stubGlobal(
      'fetch',
      vi
        .fn()
        .mockResolvedValueOnce(jsonResponse(200, administrator))
        .mockResolvedValueOnce(jsonResponse(500, { detail: 'Unable to load users' }))
        .mockResolvedValueOnce(jsonResponse(200, []))
        .mockResolvedValueOnce(jsonResponse(200, managedUserPageFixture([administrator]))),
    )
    const wrapper = mount(App)
    await flushPromises()
    await flushPromises()
    expect(wrapper.get('[role="alert"]').text()).toBe(
      'Users could not be loaded. Please try again.',
    )
    await wrapper.get('[aria-label="Retry loading users"]').trigger('click')
    await flushPromises()
    expect(wrapper.findAll('tbody tr')).toHaveLength(1)
  })

  it('edits a user without changing the password and updates the profile name', async () => {
    window.history.replaceState(null, '', '#users')
    const fetchMock = vi
      .fn()
      .mockResolvedValueOnce(jsonResponse(200, administrator))
      .mockResolvedValueOnce(jsonResponse(200, managedUserPageFixture([administrator])))
      .mockResolvedValueOnce(jsonResponse(200, []))
      .mockResolvedValueOnce(jsonResponse(200, []))
      .mockResolvedValueOnce(
        jsonResponse(200, { ...administrator, username: 'renamed', email: 'new-address' }),
      )
    vi.stubGlobal('fetch', fetchMock)
    const wrapper = mount(App)
    await flushPromises()
    await flushPromises()
    await wrapper.get('[aria-label="Edit alice"]').trigger('click')
    expect(wrapper.get('h1').text()).toBe('alice')
    expect((wrapper.get('#edit-username').element as HTMLInputElement).value).toBe('alice')
    expect((wrapper.get('#edit-firstname').element as HTMLInputElement).value).toBe('Alice')
    expect((wrapper.get('#edit-lastname').element as HTMLInputElement).value).toBe('Example')
    expect((wrapper.get('#edit-password').element as HTMLInputElement).value).toBe('')
    expect(wrapper.get('#edit-role').text()).toContain('Administrator')
    expect(wrapper.get('#edit-role').attributes('disabled')).toBeUndefined()
    await wrapper.get('#edit-username').setValue('renamed')
    await wrapper.get('#edit-email').setValue('new-address')
    await wrapper.get('form').trigger('submit')
    await flushPromises()
    expect(fetchMock).toHaveBeenLastCalledWith(
      '/api/users/1',
      expect.objectContaining({
        method: 'PUT',
        body: JSON.stringify({
          username: 'renamed',
          firstname: 'Alice',
          lastname: 'Example',
          email: 'new-address',
          role: 'admin',
          is_disabled: false,
          roles_and_responsibilities: [],
        }),
      }),
    )
    expect(wrapper.get('h1').text()).toBe('Marketplace users')
    expect(wrapper.get('tbody').text()).toContain('renamed')
    await wrapper.get('nav[aria-label="Primary navigation"] a[href="#discover"]').trigger('click')
    await flushPromises()
    expect(wrapper.get('.profile-menu summary').attributes('aria-label')).toBe("renamed's profile")
  })

  it('cancels user editing without saving', async () => {
    window.history.replaceState(null, '', '#users')
    const fetchMock = vi
      .fn()
      .mockResolvedValueOnce(jsonResponse(200, administrator))
      .mockResolvedValueOnce(jsonResponse(200, managedUserPageFixture([administrator])))
      .mockResolvedValueOnce(jsonResponse(200, []))
      .mockResolvedValueOnce(jsonResponse(200, []))
    vi.stubGlobal('fetch', fetchMock)
    const wrapper = mount(App)
    await flushPromises()
    await flushPromises()
    await wrapper.get('[aria-label="Edit alice"]').trigger('click')
    await wrapper.get('#edit-username').setValue('discarded')
    await wrapper.get('button.cancel').trigger('click')
    expect(wrapper.get('tbody').text()).toContain('alice')
    expect(fetchMock).toHaveBeenCalledTimes(4)
  })

  it('assigns a domain responsibility through the user editor', async () => {
    // A domain assignment is a responsibility, separate from the platform role.
    window.history.replaceState(null, '', '#users')
    const domain = { id: 10, name: 'Finance', description: 'Finance data', functional_owner_id: 2 }
    const fetchMock = vi
      .fn()
      .mockResolvedValueOnce(jsonResponse(200, administrator))
      .mockResolvedValueOnce(jsonResponse(200, managedUserPageFixture([administrator])))
      .mockResolvedValueOnce(jsonResponse(200, [domain]))
      .mockResolvedValueOnce(jsonResponse(200, [domain]))
      .mockResolvedValueOnce(
        jsonResponse(200, {
          ...administrator,
          is_disabled: false,
          roles_and_responsibilities: [
            {
              id: 1,
              role: 'steward',
              role_label: 'Steward',
              description: 'Finance stewardship',
              domain,
            },
          ],
        }),
      )
    vi.stubGlobal('fetch', fetchMock)
    const wrapper = mount(App)
    await flushPromises()
    await wrapper.get('[aria-label="Edit alice"]').trigger('click')
    await flushPromises()
    HTMLDialogElement.prototype.showModal = function () {
      this.setAttribute('open', '')
    }
    HTMLDialogElement.prototype.close = function () {
      this.removeAttribute('open')
    }
    await wrapper.get('.responsibility-add-button').trigger('click')
    await chooseSelectOption(wrapper, 'new-responsibility-role', 'Steward')
    await chooseSelectOption(wrapper, 'new-responsibility-domain', 'Finance')
    await wrapper.get('dialog .save-button').trigger('click')
    expect(wrapper.get('.responsibilities-table').text()).toContain('Finance')
    await wrapper.get('form').trigger('submit')
    await flushPromises()
    const [, requestOptions] = fetchMock.mock.lastCall as [string, RequestInit]
    expect(JSON.parse(requestOptions.body as string)).toMatchObject({
      firstname: 'Alice',
      lastname: 'Example',
      role: 'admin',
      is_disabled: false,
      roles_and_responsibilities: [{ domain_id: 10, role: 'steward' }],
    })
  })

  it('blocks mismatched new passwords and preserves input on save failure', async () => {
    window.history.replaceState(null, '', '#users')
    const fetchMock = vi
      .fn()
      .mockResolvedValueOnce(jsonResponse(200, administrator))
      .mockResolvedValueOnce(jsonResponse(200, managedUserPageFixture([administrator])))
      .mockResolvedValueOnce(jsonResponse(200, []))
      .mockResolvedValueOnce(jsonResponse(200, []))
      .mockResolvedValueOnce(jsonResponse(409, { detail: 'Username is already taken' }))
    vi.stubGlobal('fetch', fetchMock)
    const wrapper = mount(App)
    await flushPromises()
    await flushPromises()
    await wrapper.get('[aria-label="Edit alice"]').trigger('click')
    await flushPromises()
    await wrapper.get('#edit-password').setValue('a')
    await wrapper.get('#edit-confirmation').setValue('b')
    await wrapper.get('form').trigger('submit')
    expect(wrapper.get('[role="alert"]').text()).toBe('Passwords do not match.')
    expect(fetchMock).toHaveBeenCalledTimes(4)
    await wrapper.get('#edit-confirmation').setValue('a')
    await wrapper.get('form').trigger('submit')
    await flushPromises()
    expect(wrapper.get('[role="alert"]').text()).toBe('Username is already taken')
    expect((wrapper.get('#edit-password').element as HTMLInputElement).value).toBe('a')
    expect(fetchMock).toHaveBeenLastCalledWith(
      '/api/users/1',
      expect.objectContaining({
        body: JSON.stringify({
          username: 'alice',
          firstname: 'Alice',
          lastname: 'Example',
          email: alice.email,
          role: 'admin',
          is_disabled: false,
          roles_and_responsibilities: [],
          password: 'a',
        }),
      }),
    )
  })

  it('allows an admin to save a selected role', async () => {
    window.history.replaceState(null, '', '#users')
    const fetchMock = vi
      .fn()
      .mockResolvedValueOnce(jsonResponse(200, { ...alice, role: 'admin' }))
      .mockResolvedValueOnce(jsonResponse(200, managedUserPageFixture([alice])))
      .mockResolvedValueOnce(jsonResponse(200, []))
      .mockResolvedValueOnce(jsonResponse(200, []))
      .mockResolvedValueOnce(jsonResponse(200, { ...alice, role: 'admin' }))
    vi.stubGlobal('fetch', fetchMock)
    const wrapper = mount(App)
    await flushPromises()
    await flushPromises()
    await wrapper.get('[aria-label="Edit alice"]').trigger('click')
    const dropdown = wrapper.get('#edit-role')
    expect(dropdown.attributes('disabled')).toBeUndefined()
    await dropdown.trigger('click')
    await flushPromises()
    expect(
      [...document.querySelectorAll('#edit-role-listbox .app-select__option-label')].map((option) =>
        option.textContent?.trim(),
      ),
    ).toEqual(['Guest', 'Administrator'])
    await dropdown.trigger('keydown', { key: 'Escape' })
    await chooseSelectOption(wrapper, 'edit-role', 'Administrator')
    await wrapper.get('form').trigger('submit')
    await flushPromises()
    expect(fetchMock).toHaveBeenLastCalledWith(
      '/api/users/1',
      expect.objectContaining({
        method: 'PUT',
        body: JSON.stringify({
          username: 'alice',
          firstname: 'Alice',
          lastname: 'Example',
          email: alice.email,
          role: 'admin',
          is_disabled: false,
          roles_and_responsibilities: [],
        }),
      }),
    )
    expect(wrapper.get('h1').text()).toBe('Marketplace users')
  })

  it('opens the administrator domain overview and returns to Discover', async () => {
    window.history.replaceState(null, '', '#admin/domains')
    vi.stubGlobal(
      'fetch',
      vi
        .fn()
        .mockResolvedValueOnce(jsonResponse(200, administrator))
        .mockResolvedValueOnce(jsonResponse(200, [])),
    )
    const wrapper = mount(App)
    await flushPromises()
    await flushPromises()
    expect(wrapper.get('h1').text()).toBe('Business domains at your organization')
    expect(wrapper.text()).toContain('No domains have been created')
    expect(wrapper.find('.welcome').exists()).toBe(false)
    await wrapper.get('nav[aria-label="Primary navigation"] a[href="#discover"]').trigger('click')
    await flushPromises()
    expect(wrapper.get('h1').text()).toBe('Discover trusted data')
  })

  it('loads all domain pages and displays their fields', async () => {
    window.history.replaceState(null, '', '#admin/domains')
    const page = Array.from({ length: 100 }, (_, index) => ({
      id: index + 1,
      name: `Domain ${index + 1}`,
      description: 'Description',
      functional_owner_id: 1,
    }))
    const fetchMock = vi
      .fn()
      .mockResolvedValueOnce(jsonResponse(200, administrator))
      .mockResolvedValueOnce(jsonResponse(200, page))
      .mockResolvedValueOnce(
        jsonResponse(200, [
          { id: 101, name: 'Last domain', description: 'Last description', functional_owner_id: 2 },
        ]),
      )
      .mockResolvedValueOnce(
        jsonResponse(200, [
          alice,
          {
            ...alice,
            id: 2,
            username: 'bob',
            firstname: '',
            lastname: '',
            is_disabled: false,
            roles_and_responsibilities: [],
            email: '',
            role: 'guest',
          },
        ]),
      )
    vi.stubGlobal('fetch', fetchMock)
    const wrapper = mount(App)
    await flushPromises()
    await flushPromises()
    expect(fetchMock).toHaveBeenNthCalledWith(
      2,
      '/api/admin/domains?offset=0&limit=100',
      expect.objectContaining({ method: 'GET' }),
    )
    expect(fetchMock).toHaveBeenNthCalledWith(
      3,
      '/api/admin/domains?offset=100&limit=100',
      expect.objectContaining({ method: 'GET' }),
    )
    expect(fetchMock).toHaveBeenLastCalledWith(
      '/api/users/identities?ids=1&ids=2',
      expect.objectContaining({ method: 'GET' }),
    )
    expect(wrapper.findAll('tbody tr')).toHaveLength(101)
    const rows = wrapper.findAll('tbody tr')
    const cells = rows[rows.length - 1].findAll('td').map((cell) => cell.text())
    expect(cells.slice(0, 3)).toEqual(['101', 'Last domain', 'Last description'])
    expect(rows[rows.length - 1].get('.user-link > span:last-child').text()).toBe('bob')
    expect(rows[rows.length - 1].find('[aria-label="Edit Last domain"]').exists()).toBe(true)
    expect((rows[rows.length - 1].get('button').element as HTMLButtonElement).disabled).toBe(false)
    expect((rows[0].get('button').element as HTMLButtonElement).disabled).toBe(false)
    expect(rows[0].findAll('td')[3].text()).toContain('Alice Example')
    expect(wrapper.get('thead').text()).not.toContain('Functional owner ID')
  })

  it('retries domain loading after an API error', async () => {
    window.history.replaceState(null, '', '#admin/domains')
    vi.stubGlobal(
      'fetch',
      vi
        .fn()
        .mockResolvedValueOnce(jsonResponse(200, administrator))
        .mockResolvedValueOnce(jsonResponse(500, { detail: 'Unable to load domains' }))
        .mockResolvedValueOnce(jsonResponse(200, [])),
    )
    const wrapper = mount(App)
    await flushPromises()
    await flushPromises()
    expect(wrapper.get('[role="alert"]').text()).toBe(
      'Domains could not be loaded. Please try again.',
    )
    expect(wrapper.text()).not.toContain('No domains exist.')
    await wrapper.get('[aria-label="Retry loading domains"]').trigger('click')
    await flushPromises()
    expect(wrapper.text()).toContain('No domains have been created')
  })

  it('creates a domain using a database user selected from the owner dropdown', async () => {
    window.history.replaceState(null, '', '#admin/domains')
    const bob = {
      ...alice,
      id: 2,
      username: 'bob',
      firstname: '',
      lastname: '',
      is_disabled: false,
      roles_and_responsibilities: [],
      email: '',
      role: 'guest',
    }
    const domain = {
      id: 10,
      name: 'Customers',
      description: 'Customer data',
      functional_owner_id: 2,
    }
    const fetchMock = vi
      .fn()
      .mockResolvedValueOnce(jsonResponse(200, { ...alice, role: 'admin' }))
      .mockResolvedValueOnce(jsonResponse(200, []))
      .mockResolvedValueOnce(jsonResponse(200, [alice, bob]))
      .mockResolvedValueOnce(jsonResponse(201, domain))
      .mockResolvedValueOnce(jsonResponse(200, [domain]))
      .mockResolvedValueOnce(jsonResponse(200, [alice, bob]))
    stubDomainEditorFetch(fetchMock)
    const wrapper = mount(App)
    await flushPromises()
    await flushPromises()
    await wrapper.get('.domains header button').trigger('click')
    expect(wrapper.get('h1').text()).toBe('Create new domain')
    expect(wrapper.get('[role="status"]').text()).toBe('Loading users...')
    await flushPromises()
    expect(fetchMock).toHaveBeenLastCalledWith(
      '/api/users/identities?ids=1',
      expect.objectContaining({ method: 'GET' }),
    )
    expect(wrapper.get('#domain-owner .app-select__value').text()).toBe('Alice Example')
    await wrapper.get('#domain-name').setValue('Customers')
    await wrapper.get('#domain-description').setValue('Customer data')
    await chooseSelectOption(wrapper, 'domain-owner', 'bob')
    await wrapper.get('form').trigger('submit')
    await flushPromises()
    expect(fetchMock).toHaveBeenNthCalledWith(
      4,
      '/api/domains',
      expect.objectContaining({
        method: 'POST',
        body: JSON.stringify({
          name: 'Customers',
          description: 'Customer data',
          functional_owner_id: 2,
          icon: 'layers-3',
          parent_domain_id: null,
        }),
      }),
    )
    expect(wrapper.get('h1').text()).toBe('Business domains at your organization')
    expect(wrapper.get('tbody').text()).toContain('Customers')
    expect(wrapper.findAll('tbody td')[3].text()).toContain('bob')
  })

  it('defaults administrator ownership to themselves and cancels without creating a domain', async () => {
    window.history.replaceState(null, '', '#admin/domains')
    const fetchMock = vi
      .fn()
      .mockResolvedValueOnce(jsonResponse(200, administrator))
      .mockResolvedValueOnce(jsonResponse(200, []))
      .mockResolvedValueOnce(jsonResponse(200, [alice, { id: 2, username: 'bob' }]))
    stubDomainEditorFetch(fetchMock)
    const wrapper = mount(App)
    await flushPromises()
    await flushPromises()
    await wrapper.get('.domains header button').trigger('click')
    await flushPromises()
    expect(wrapper.get('#domain-owner .app-select__value').text()).toBe('Alice Example')
    await wrapper.get('#domain-owner').trigger('click')
    await flushPromises()
    const unavailableOwner = [
      ...document.querySelectorAll<HTMLButtonElement>('[role="option"]'),
    ].find((option) => option.textContent?.includes('bob'))
    expect(unavailableOwner?.disabled).toBe(false)
    await wrapper.get('.domain-form-actions button[type="button"]').trigger('click')
    expect(wrapper.text()).toContain('No domains have been created')
    expect(fetchMock).toHaveBeenCalledTimes(3)
  })

  it('retries loading owner choices and preserves the form on create errors', async () => {
    window.history.replaceState(null, '', '#admin/domains')
    stubDomainEditorFetch(
      vi
        .fn()
        .mockResolvedValueOnce(jsonResponse(200, administrator))
        .mockResolvedValueOnce(jsonResponse(200, []))
        .mockResolvedValueOnce(jsonResponse(500, { detail: 'Users unavailable' }))
        .mockResolvedValueOnce(jsonResponse(200, [alice]))
        .mockResolvedValueOnce(jsonResponse(409, { detail: 'Domain could not be saved' })),
    )
    const wrapper = mount(App)
    await flushPromises()
    await flushPromises()
    await wrapper.get('.domains header button').trigger('click')
    await flushPromises()
    expect(wrapper.get('[role="alert"]').text()).toBe('Users unavailable')
    expect((wrapper.get('button[type="submit"]').element as HTMLButtonElement).disabled).toBe(true)
    await wrapper.get('.form-message--error button').trigger('click')
    await flushPromises()
    await wrapper.get('#domain-name').setValue('Customers')
    await wrapper.get('form').trigger('submit')
    await flushPromises()
    expect(wrapper.get('[role="alert"]').text()).toBe('Domain could not be saved')
    expect((wrapper.get('#domain-name').element as HTMLInputElement).value).toBe('Customers')
  })

  it('edits a domain with prefilled fields and refreshes the overview', async () => {
    window.history.replaceState(null, '', '#admin/domains')
    const domain = {
      id: 10,
      name: 'Customers',
      description: 'Customer data',
      functional_owner_id: 1,
    }
    const updated = {
      ...domain,
      name: 'Clients',
      description: 'Client data',
      functional_owner_id: 2,
    }
    const bob = {
      ...alice,
      id: 2,
      username: 'bob',
      firstname: '',
      lastname: '',
      is_disabled: false,
      roles_and_responsibilities: [],
      email: '',
      role: 'guest',
    }
    const fetchMock = vi
      .fn()
      .mockResolvedValueOnce(jsonResponse(200, { ...alice, role: 'admin' }))
      .mockResolvedValueOnce(jsonResponse(200, [domain]))
      .mockResolvedValueOnce(jsonResponse(200, [alice, bob]))
      .mockResolvedValueOnce(jsonResponse(200, [alice, bob]))
      .mockResolvedValueOnce(jsonResponse(200, updated))
      .mockResolvedValueOnce(jsonResponse(200, [updated]))
      .mockResolvedValueOnce(jsonResponse(200, [alice, bob]))
    stubDomainEditorFetch(fetchMock)
    const wrapper = mount(App)
    await flushPromises()
    await flushPromises()
    await wrapper.get('[aria-label="Edit Customers"]').trigger('click')
    await flushPromises()
    expect(wrapper.get('h1').text()).toBe('Customers')
    expect((wrapper.get('#domain-name').element as HTMLInputElement).value).toBe('Customers')
    expect((wrapper.get('#domain-description').element as HTMLTextAreaElement).value).toBe(
      'Customer data',
    )
    expect(wrapper.get('#domain-owner .app-select__value').text()).toBe('Alice Example')
    await wrapper.get('#domain-name').setValue('Clients')
    await wrapper.get('#domain-description').setValue('Client data')
    await chooseSelectOption(wrapper, 'domain-owner', 'bob')
    await wrapper.get('form').trigger('submit')
    await flushPromises()
    expect(fetchMock).toHaveBeenNthCalledWith(
      5,
      '/api/domains/10',
      expect.objectContaining({
        method: 'PUT',
        body: JSON.stringify({
          name: 'Clients',
          description: 'Client data',
          functional_owner_id: 2,
          icon: 'layers-3',
          parent_domain_id: null,
        }),
      }),
    )
    expect(wrapper.get('h1').text()).toBe('Business domains at your organization')
    expect(wrapper.get('tbody').text()).toContain('Clients')
    expect(wrapper.get('tbody .user-link > span:last-child').text()).toBe('bob')
  })

  it('cancels administrator domain editing without saving', async () => {
    window.history.replaceState(null, '', '#admin/domains')
    const domain = {
      id: 10,
      name: 'Customers',
      description: 'Customer data',
      functional_owner_id: 1,
    }
    const fetchMock = vi
      .fn()
      .mockResolvedValueOnce(jsonResponse(200, administrator))
      .mockResolvedValueOnce(jsonResponse(200, [domain]))
      .mockResolvedValueOnce(jsonResponse(200, [alice]))
      .mockResolvedValueOnce(jsonResponse(200, [alice]))
    stubDomainEditorFetch(fetchMock)
    const wrapper = mount(App)
    await flushPromises()
    await flushPromises()
    await wrapper.get('[aria-label="Edit Customers"]').trigger('click')
    await flushPromises()
    expect(wrapper.get('#domain-owner').attributes('disabled')).toBeUndefined()
    await wrapper.get('#domain-name').setValue('Discarded')
    await wrapper.get('.domain-form-actions .secondary-button').trigger('click')
    resolveUnsavedDecision(true)
    await flushPromises()
    expect(wrapper.get('tbody').text()).toContain('Customers')
    expect(fetchMock).toHaveBeenCalledTimes(4)
  })

  it('preserves domain edits when saving fails', async () => {
    window.history.replaceState(null, '', '#admin/domains')
    const domain = { id: 10, name: 'Customers', description: '', functional_owner_id: 1 }
    stubDomainEditorFetch(
      vi
        .fn()
        .mockResolvedValueOnce(jsonResponse(200, administrator))
        .mockResolvedValueOnce(jsonResponse(200, [domain]))
        .mockResolvedValueOnce(jsonResponse(200, [alice]))
        .mockResolvedValueOnce(jsonResponse(200, [alice]))
        .mockResolvedValueOnce(jsonResponse(409, { detail: 'Domain could not be saved' })),
    )
    const wrapper = mount(App)
    await flushPromises()
    await flushPromises()
    await wrapper.get('[aria-label="Edit Customers"]').trigger('click')
    await flushPromises()
    await wrapper.get('#domain-name').setValue('Keep my edits')
    await wrapper.get('form').trigger('submit')
    await flushPromises()
    expect(wrapper.get('[role="alert"]').text()).toBe('Domain could not be saved')
    expect((wrapper.get('#domain-name').element as HTMLInputElement).value).toBe('Keep my edits')
  })
})

// Readiness has focused coverage and must not consume sequential authentication/route fixtures.
vi.mock('./services/agentReadiness', () => ({
  getAgentReadiness: vi.fn(async () => ({ ready: false, reason: 'missing_credentials' })),
}))
