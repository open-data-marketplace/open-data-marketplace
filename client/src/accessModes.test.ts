import { mount, shallowMount } from '@vue/test-utils'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { defineComponent } from 'vue'
import App from './App.vue'
import WelcomePage from './components/application/WelcomePage.vue'
import MarketplaceHome from './components/discover/MarketplaceHome.vue'
import { flushAsyncViews } from './testUtils'
import { requestSignIn, setAnonymousVisitor } from './services/accessState'
import {
  protectedRoute,
  publicDetailEndpoint,
  routeDetailEndpoints,
  safeReturnRoute,
} from './services/applicationAccess'

const person = {
  id: 81,
  username: 'visitor',
  firstname: 'Visit',
  lastname: 'Example',
  email: 'visit@example.test',
  role: 'guest',
  is_disabled: false,
  roles_and_responsibilities: [],
}
const Shell = defineComponent({
  props: ['user', 'registrationEnabled'],
  emits: ['signin', 'logout'],
  template: `<section><h1>Marketplace home</h1><button v-if="!user" @click="$emit('signin')">Sign in / Register</button><button v-else @click="$emit('logout')">Log out</button></section>`,
})
let wrapper: ReturnType<typeof mount> | undefined

it('watches primary catalogue and nested concept reads without watching unrelated subresources', () => {
  expect(routeDetailEndpoints('business-layer/collections/32/graph')).toContain('/glossaries/32')
  expect(routeDetailEndpoints('assets/5/edit')).toContain('/data-assets/5/edit')
  expect(routeDetailEndpoints('logical-data-models/7/entities/9/edit')).toEqual([
    '/logical-data-models/7/entities/9',
    '/logical-data-models/7/entities/9/links',
  ])
  expect(routeDetailEndpoints('products/5')).not.toContain('/data-products/5/assets')
  expect(routeDetailEndpoints('products')).toEqual([])
})
let mode: 'public' | 'private' = 'public'
let session: (typeof person & { start_domain_id?: number | null }) | null = null
let failConfig = false
let invalidSession = false
const modal = Object.getOwnPropertyDescriptor(HTMLDialogElement.prototype, 'showModal')
const response = (value: unknown, status = 200) =>
  new Response(JSON.stringify(value), { status, headers: { 'Content-Type': 'application/json' } })

it('keeps maturity reports protected while quality monitoring is public', () => {
  expect(protectedRoute('data-management-maturity?tab=definitions')).toBe(true)
  expect(protectedRoute('logical-data-models')).toBe(true)
  expect(protectedRoute('business-rules?checks=true')).toBe(true)
  expect(safeReturnRoute('business-rules?checks=true')).toBe('business-rules?checks=true')
  expect(protectedRoute('logical-data-models/23/entities')).toBe(true)
  expect(protectedRoute('logical-data-models/23/diagram')).toBe(true)
  expect(protectedRoute('logical-data-models/23/attributes?entity=11')).toBe(true)
  expect(protectedRoute('logical-data-models/23/ai-mapper?analysis=7')).toBe(true)
  expect(safeReturnRoute('logical-data-models/23/ai-mapper?analysis=7')).toBe(
    'logical-data-models/23/ai-mapper?analysis=7',
  )
  expect(safeReturnRoute('data-management-maturity?tab=definitions')).toBe(
    'data-management-maturity?tab=definitions',
  )
  expect(protectedRoute('data-quality')).toBe(false)
  expect(protectedRoute('users/40/data-issues?severity=high')).toBe(true)
  expect(protectedRoute('data-quality/checks?outcome=fail')).toBe(false)
  expect(protectedRoute('data-quality?quality=red')).toBe(false)
  expect(protectedRoute('data-quality/checks/1/edit')).toBe(true)
  expect(safeReturnRoute('data-quality?quality=red')).toBe('data-quality?quality=red')
})

beforeEach(() => {
  // Mode/session fixtures exercise bootstrap and transitions without unrelated catalogue API reads.
  window.history.replaceState(null, '', '/#discover')
  sessionStorage.clear()
  localStorage.clear()
  mode = 'public'
  session = null
  failConfig = false
  invalidSession = false
  setAnonymousVisitor(false)
  Object.defineProperty(HTMLDialogElement.prototype, 'showModal', {
    configurable: true,
    value(this: HTMLDialogElement) {
      this.setAttribute('open', '')
    },
  })
  vi.stubGlobal(
    'fetch',
    vi.fn(async (input: RequestInfo | URL) => {
      const path = new URL(String(input), 'http://localhost').pathname
      if (path === '/api/config/public')
        return response(
          { access_mode: mode, authentication_enabled: true, registration_enabled: true },
          failConfig ? 503 : 200,
        )
      if (path === '/api/auth/session') return response(session, invalidSession ? 401 : 200)
      if (path === '/api/auth/providers')
        return response({ local: true, microsoft: false, google: false })
      if (path === '/api/auth/login') {
        session = person
        return response(person)
      }
      if (path === '/api/auth/logout') {
        session = null
        return new Response(null, { status: 204 })
      }
      return response({ detail: 'Public metadata not found' }, 404)
    }),
  )
})
afterEach(() => {
  // Global visitor state and dialog prototypes must not leak into existing authenticated tests.
  wrapper?.unmount()
  wrapper = undefined
  setAnonymousVisitor(false)
  vi.unstubAllGlobals()
  if (modal) Object.defineProperty(HTMLDialogElement.prototype, 'showModal', modal)
  else Reflect.deleteProperty(HTMLDialogElement.prototype, 'showModal')
})
async function open() {
  wrapper = mount(App, { global: { stubs: { WelcomePage: Shell } }, attachTo: document.body })
  await flushAsyncViews()
  return wrapper
}

it('opens the existing shell without a session and does not call /me', async () => {
  const w = await open()
  expect(w.text()).toContain('Marketplace home')
  expect(w.find('.login-page').exists()).toBe(false)
  expect(vi.mocked(fetch).mock.calls.some(([input]) => String(input).includes('/auth/me'))).toBe(
    false,
  )
})
it.each([
  ['/', '#domains/11'],
  ['/#discover', '#discover'],
  ['/#products/23', '#products/23'],
  ['/products/23', ''],
])('uses a saved Data Domain only when opening the root at %s', async (entry, destination) => {
  // Explicit hash and path links keep their original destination.
  session = { ...person, start_domain_id: 11 }
  window.history.replaceState(null, '', entry)
  await open()
  expect(window.location.hash).toBe(destination)
  if (entry === '/products/23') expect(window.location.pathname).toBe(entry)
})

it('fails closed when backend configuration is unavailable', async () => {
  failConfig = true
  const w = await open()
  expect(w.text()).toContain('Marketplace unavailable')
  expect(w.text()).not.toContain('Marketplace home')
})
it('does not turn invalid credentials into public browsing', async () => {
  invalidSession = true
  const w = await open()
  expect(w.text()).not.toContain('Marketplace home')
  expect(w.text()).toContain('Sign in again')
})
it.each(['network', 'server'] as const)(
  'shows a retryable error when clearing an expired session fails with a %s error',
  async (failure) => {
    invalidSession = true
    window.history.replaceState(null, '', '/#products')
    sessionStorage.setItem('marketplace.auth.returnTo', 'products/23')
    const originalFetch = fetch
    let attempts = 0
    vi.stubGlobal(
      'fetch',
      vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
        if (String(input) === '/api/auth/logout' && ++attempts === 1) {
          if (failure === 'network') throw new TypeError('Failed to fetch')
          return response({ detail: 'Unavailable' }, 503)
        }
        return originalFetch(input, init)
      }),
    )
    const w = await open()
    await w.get('.session-reset').trigger('click')
    await flushAsyncViews()
    expect(w.get('#expired-session-error').attributes('role')).toBe('alert')
    expect(w.get('#expired-session-error').text()).toContain('could not be cleared')
    expect(w.get('.session-reset').attributes('aria-describedby')).toBe(
      'expired-session-help expired-session-error',
    )
    expect(w.get('.session-reset').text()).toBe('Retry clearing session')
    expect(w.text()).toContain('Sign in again')
    expect(w.text()).not.toContain('Marketplace home')
    expect(sessionStorage.getItem('marketplace.auth.returnTo')).toBe('products/23')
    await w.get('.session-reset').trigger('click')
    await flushAsyncViews()
    expect(attempts).toBe(2)
    expect(w.text()).toContain('Marketplace home')
    expect(window.location.hash).toBe('#discover')
    expect(w.find('#expired-session-error').exists()).toBe(false)
    expect(sessionStorage.getItem('marketplace.auth.returnTo')).toBeNull()
  },
)
it('disables expired-session clearing until the server confirms cookie removal', async () => {
  invalidSession = true
  const originalFetch = fetch
  let finishLogout!: (response: Response) => void
  const pendingLogout = new Promise<Response>((resolve) => {
    finishLogout = resolve
  })
  const fetchMock = vi.fn(async (input: RequestInfo | URL, init?: RequestInit) =>
    String(input) === '/api/auth/logout' ? pendingLogout : originalFetch(input, init),
  )
  vi.stubGlobal('fetch', fetchMock)
  const w = await open()
  await w.get('.session-reset').trigger('click')
  expect(w.get('.session-reset').text()).toBe('Clearing expired session…')
  expect(w.get('.session-reset').attributes('disabled')).toBeDefined()
  expect(w.get('.session-reset').attributes('aria-busy')).toBe('true')
  expect(w.text()).not.toContain('Marketplace home')
  await w.get('.session-reset').trigger('click')
  expect(
    fetchMock.mock.calls.filter(([input]) => String(input) === '/api/auth/logout'),
  ).toHaveLength(1)
  finishLogout(new Response(null, { status: 204 }))
  await flushAsyncViews()
  expect(w.text()).toContain('Marketplace home')
})
it.each([
  ['/', '#domains/11'],
  ['/#products/23', '#products/23'],
])('resolves %s after signing in with a saved start page', async (entry, destination) => {
  // Completing local sign-in follows the same precedence as restoring an existing session.
  mode = 'private'
  window.history.replaceState(null, '', entry)
  const originalFetch = fetch
  vi.stubGlobal(
    'fetch',
    vi.fn(async (input: RequestInfo | URL, init?: RequestInit) =>
      String(input) === '/api/auth/login'
        ? response({ ...person, start_domain_id: 11 })
        : originalFetch(input, init),
    ),
  )
  const w = await open()
  expect(w.find('.login-page').exists()).toBe(true)
  await w.get('#username').setValue('visitor')
  await w.get('#password').setValue('Fixture-Password9!')
  await w.get('form').trigger('submit')
  await flushAsyncViews()
  expect(w.text()).toContain('Marketplace home')
  expect(window.location.hash).toBe(destination)
})
it('normalizes encoded route separators when restoring a private deep link', async () => {
  mode = 'private'
  window.history.replaceState(null, '', '/#products%2F23')
  const w = await open()
  expect(sessionStorage.getItem('marketplace.auth.returnTo')).toBe('products/23')
  await w.get('#username').setValue('visitor')
  await w.get('#password').setValue('Fixture-Password9!')
  await w.get('form').trigger('submit')
  await flushAsyncViews()
  expect(window.location.hash).toBe('#products/23')
})
it('opens contribution authentication only after an explicit action and never replays it', async () => {
  const w = await open()
  expect(w.find('.authentication-prompt').exists()).toBe(false)
  requestSignIn('products/create')
  await flushAsyncViews()
  expect(w.text()).toContain('Sign in to contribute')
  await w.get('.authentication-prompt__actions button:last-child').trigger('click')
  await flushAsyncViews()
  await w.get('#username').setValue('visitor')
  await w.get('#password').setValue('Fixture-Password9!')
  await w.get('form').trigger('submit')
  await flushAsyncViews()
  expect(window.location.hash).toBe('#products/create')
  expect(
    vi.mocked(fetch).mock.calls.some(([input]) => String(input).includes('/api/data-products')),
  ).toBe(false)
})
it.each(['public', 'private'] as const)(
  'logs out into the appropriate %s entry experience',
  async (selectedMode) => {
    mode = selectedMode
    session = person
    const w = await open()
    await w.get('button').trigger('click')
    await flushAsyncViews()
    expect(w.find('.login-page').exists()).toBe(selectedMode === 'private')
  },
)
it.each([true, false])(
  'extends the real header for anonymous visitors; registration=%s',
  async (registrationEnabled) => {
    setAnonymousVisitor(true)
    wrapper = shallowMount(WelcomePage, { props: { registrationEnabled } })
    await flushAsyncViews()
    expect(wrapper.get('.account-entry').attributes('aria-label')).toBe(
      registrationEnabled ? 'Sign in / Register' : 'Sign in',
    )
    expect(wrapper.find('.profile-menu').exists()).toBe(false)
    await wrapper.get('.account-entry').trigger('click')
    expect(wrapper.emitted('signin')).toHaveLength(1)
  },
)
describe('safe internal return destinations', () => {
  it('keeps owner profiles and owned collections public, but protects administration and edits', () => {
    // Contact links behave the same throughout public browsing and sign-out.
    for (const route of ['users/1', 'users/1/data-products']) {
      expect(protectedRoute(route)).toBe(false)
      expect(publicDetailEndpoint(route)).toBe('/public/users/1')
    }
    expect(protectedRoute('users')).toBe(true)
    expect(protectedRoute('users/1/edit')).toBe(true)
  })
  it.each([
    'https://evil.test',
    '//evil.test',
    'javascript:alert(1)',
    '../admin',
    'products/../users',
    'products\\1',
  ])('rejects %s', (value) => expect(safeReturnRoute(value)).toBeUndefined())
  it('accepts legitimate internal route context', () =>
    expect(safeReturnRoute('#products/23?tab=overview')).toBe('products/23?tab=overview'))
  it('accepts the Logical Data Model and entity-list hierarchy', () =>
    expect(safeReturnRoute('#logical-data-models/23/entities?q=customer')).toBe(
      'logical-data-models/23/entities?q=customer',
    ))
  it('normalizes encoded path separators without changing query parameters', () =>
    expect(safeReturnRoute('#products%2F23?tab=overview')).toBe('products/23?tab=overview'))
})

it('retains the existing SSO error screen after a failed public sign-in', async () => {
  window.history.replaceState(null, '', '/?auth_error=provider#discover')
  const w = await open()
  expect(w.find('.login-page').exists()).toBe(true)
  expect(w.text()).toContain('Single sign-on could not be completed')
})

it('restores only a validated stored destination after an SSO session returns', async () => {
  session = person
  sessionStorage.setItem('marketplace.auth.returnTo', 'products/23')
  const w = await open()
  expect(w.text()).toContain('Marketplace home')
  expect(window.location.hash).toBe('#products/23')
  expect(sessionStorage.getItem('marketplace.auth.returnTo')).toBeNull()
})

it('revalidates entry mode when the application regains focus', async () => {
  const w = await open()
  mode = 'private'
  window.dispatchEvent(new Event('focus'))
  await flushAsyncViews()
  expect(w.find('.login-page').exists()).toBe(true)
  mode = 'public'
  window.dispatchEvent(new Event('focus'))
  await flushAsyncViews()
  expect(w.find('.login-page').exists()).toBe(false)
  expect(w.text()).toContain('Marketplace home')
})

it.each(['product/customer-360', 'domain/finance'])(
  'does not publish bundled legacy samples at %s',
  async (route) => {
    // Only backend-approved catalogue identities are eligible for public detail rendering.
    setAnonymousVisitor(true)
    wrapper = mount(MarketplaceHome, { props: { route } })
    await flushAsyncViews()
    expect(wrapper.get('h1').text()).toBe('Page not found')
    expect(wrapper.find('.detail-actions').exists()).toBe(false)
  },
)

it('does not announce personal activity as loading for an anonymous home visitor', async () => {
  // Personal feeds remain authenticated, while public browsing reaches a settled accessible state.
  setAnonymousVisitor(true)
  wrapper = mount(MarketplaceHome, { props: { route: 'discover' } })
  await flushAsyncViews()
  expect(wrapper.get('.activity-panel').attributes('aria-busy')).toBe('false')
  expect(wrapper.text()).toContain('Sign in to see your recent activity')
  expect(
    vi
      .mocked(fetch)
      .mock.calls.some(([input]) => String(input).includes('/marketplace-activities')),
  ).toBe(false)
})

it.each(['business-layer/collections/60', 'glossary/60'])(
  'requires sign-in for AI mapping while keeping %s catalogue tabs public',
  (base) => {
    // Mapping deep links cannot bypass the hidden public tab, including saved-analysis URLs.
    expect(protectedRoute(`${base}/ai-mapper`)).toBe(true)
    expect(protectedRoute(`${base}/ai-mapper?analysis=7`)).toBe(true)
    expect(protectedRoute(base)).toBe(false)
    expect(protectedRoute(`${base}/graph`)).toBe(false)
  },
)

it('allows only the public source catalogue tabs under the existing admin URL', () => {
  // Guest navigation cannot expose scan controls or metamodel administration through direct URLs.
  const base = 'admin/technical-metadata/source-systems'
  for (const route of [
    base,
    `${base}/5`,
    ...['overview', 'catalogs', 'databases', 'tables', 'columns', 'history'].map(
      (tab) => `${base}/5/${tab}`,
    ),
  ])
    expect(protectedRoute(route)).toBe(false)
  for (const tab of [
    'settings',
    'edit',
    'relationships',
    'filter-groups',
    'marketplace-catalogs',
    'data-sources',
    'catalog-mapping',
  ])
    expect(protectedRoute(`${base}/5/${tab}`)).toBe(true)
  for (const tab of ['scan-queue', 'asset-types', 'relationship-types', 'attribute-definitions'])
    expect(protectedRoute(`admin/technical-metadata/${tab}`)).toBe(true)
  expect(protectedRoute(`${base}/create`)).toBe(true)
})
