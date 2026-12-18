import { rememberViewRoute, viewReturnRoute } from './composables/usePersistentViewState'
import { mount, shallowMount } from '@vue/test-utils'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { defineComponent } from 'vue'
import { request } from './services/auth'
import App from './App.vue'
import AuthPage from './components/auth/AuthPage.vue'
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
  template: `<section><h1>Marketplace home</h1><textarea v-if="user" aria-label="Draft" /><button v-if="!user" @click="$emit('signin')">Sign in / Register</button><button v-else @click="$emit('logout')">Log out</button></section>`,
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

it.each([true, false])(
  'locks drafts during an outage and reconciles same account = %s',
  async (same) => {
    // A retry can only resume the account that owns the mounted form and return queries.
    session = person
    const w = await open()
    rememberViewRoute('products', 'q=private')
    await w.get('textarea').setValue('private draft')
    failConfig = true
    window.dispatchEvent(new Event('focus'))
    await flushAsyncViews()
    expect(w.find('dialog[open] .session-unavailable').exists()).toBe(true)
    await expect(request('/protected', 'GET')).rejects.toMatchObject({ status: 503 })
    failConfig = false
    if (!same) session = { ...person, id: person.id + 1 }
    await w.get('.session-unavailable button').trigger('click')
    await flushAsyncViews()
    expect(w.find('.session-unavailable').exists()).toBe(false)
    expect(viewReturnRoute('products')).toBe(same ? 'products?q=private' : 'products')
    expect(w.get<HTMLTextAreaElement>('textarea').element.value).toBe(same ? 'private draft' : '')
  },
)

it.each([true, false])(
  'keeps the editor locked when retry finds an expired session (401 = %s)',
  async (rejected) => {
    // Losing the session during an outage still permits same-account reauthentication.
    session = person
    const w = await open()
    await w.get('textarea').setValue('private draft')
    failConfig = true
    window.dispatchEvent(new Event('focus'))
    await flushAsyncViews()
    failConfig = false
    invalidSession = rejected
    session = null
    await w.get('.session-unavailable button').trigger('click')
    await flushAsyncViews()
    expect(w.get('textarea').isVisible()).toBe(false)
    expect(w.get('.session-recovery').text()).toContain('Sign in again')
    await w.get('#username').setValue('visitor')
    await w.get('#password').setValue('Fixture-Password9!')
    await w.get('form').trigger('submit')
    await flushAsyncViews()
    expect(w.get('textarea').isVisible()).toBe(true)
    expect(w.get<HTMLTextAreaElement>('textarea').element.value).toBe('private draft')
  },
)

it.each([true, false])(
  'ignores a superseded configuration response, success = %s',
  async (success) => {
    // A late public setting or outage must never replace a newer private decision.
    const w = await open()
    const original = fetch
    let complete!: (value: Response) => void
    const late = new Promise<Response>((resolve) => {
      complete = resolve
    })
    let first = true
    vi.stubGlobal(
      'fetch',
      vi.fn((input: RequestInfo | URL, init?: RequestInit) => {
        if (first && String(input) === '/api/config/public') {
          first = false
          return late
        }
        return original(input, init)
      }),
    )
    window.dispatchEvent(new Event('focus'))
    mode = 'private'
    window.dispatchEvent(new Event('storage'))
    await flushAsyncViews()
    complete(
      response(
        { access_mode: 'public', authentication_enabled: true, registration_enabled: true },
        success ? 200 : 503,
      ),
    )
    await flushAsyncViews()
    expect(w.find('.login-page').exists()).toBe(true)
    expect(w.find('.session-unavailable').exists()).toBe(false)
  },
)

it.each(['/api/config/public', '/api/auth/session'])(
  'bounds a stalled %s and accepts an explicit retry',
  async (endpoint) => {
    // A stalled bootstrap must not strand the visitor or accept an obsolete response.
    vi.useFakeTimers({ toFake: ['setTimeout', 'clearTimeout'] })
    try {
      const original = fetch
      let signal: AbortSignal | undefined
      vi.stubGlobal(
        'fetch',
        vi.fn((input: RequestInfo | URL, init?: RequestInit) => {
          if (String(input) === endpoint && !signal) {
            signal = init?.signal ?? undefined
            return new Promise<Response>(() => {})
          }
          return original(input, init)
        }),
      )
      const w = await open()
      await vi.advanceTimersByTimeAsync(15000)
      expect(signal?.aborted).toBe(true)
      await w.get('.session-unavailable button').trigger('click')
      await flushAsyncViews()
      expect(w.text()).toContain('Marketplace home')
    } finally {
      vi.useRealTimers()
    }
  },
)

it('allows private sign-in, return and confirmed logout when session storage is denied', async () => {
  // Session changes remain authoritative even when reading the storage object throws.
  mode = 'private'
  window.history.replaceState(null, '', '/#products%2F23')
  const storage = vi.spyOn(window, 'sessionStorage', 'get').mockImplementation(() => {
    throw new DOMException('Denied', 'SecurityError')
  })
  try {
    const w = await open()
    await w.get('#username').setValue('visitor')
    await w.get('#password').setValue('Fixture-Password9!')
    await w.get('form').trigger('submit')
    await flushAsyncViews()
    expect(window.location.hash).toBe('#products/23')
    await w.get('section button').trigger('click')
    await flushAsyncViews()
    expect(session).toBeNull()
    expect(w.find('.login-page').exists()).toBe(true)
    expect(w.text()).not.toContain('Marketplace home')
  } finally {
    storage.mockRestore()
  }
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
  // A local form does not publish an SSO destination just by opening.
  expect(sessionStorage.getItem('marketplace.auth.returnTo')).toBeNull()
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

it('clears the failed SSO destination while keeping the error and current link', async () => {
  // The provider attempt has ended, even if the visitor stays on the sign-in page.
  sessionStorage.setItem('marketplace.auth.returnTo', 'products/23')
  window.history.replaceState({ marketplacePosition: 3 }, '', '/?auth_error=provider#discover')
  const w = await open()
  expect(w.find('.login-page').exists()).toBe(true)
  expect(w.text()).toContain('Single sign-on could not be completed')
  expect(sessionStorage.getItem('marketplace.auth.returnTo')).toBeNull()
  expect(window.location.search).toBe('')
  expect(window.location.hash).toBe('#discover')
  expect(window.history.state.marketplacePosition).toBe(3)
})

it('still explains failed SSO when browser storage cannot be cleared', async () => {
  // Storage permissions must not prevent a visitor from trying another sign-in method.
  window.history.replaceState(null, '', '/?auth_error=sso')
  const storage = vi.spyOn(Storage.prototype, 'removeItem').mockImplementation(() => {
    throw new DOMException('Denied', 'SecurityError')
  })
  try {
    const w = await open()
    expect(storage).toHaveBeenCalledWith('marketplace.auth.returnTo')
    expect(w.text()).toContain('Single sign-on could not be completed')
    expect(w.find('#username').exists()).toBe(true)
  } finally {
    storage.mockRestore()
  }
})

it('restores only a validated stored destination after an SSO session returns', async () => {
  // Simulate leaving for the provider and returning to the configured site root.
  mode = 'private'
  window.history.replaceState(null, '', '/#products%2F23')
  const login = await open()
  login.getComponent(AuthPage).vm.$emit('beforeSso')
  expect(sessionStorage.getItem('marketplace.auth.returnTo')).toBe('products/23')
  login.unmount()
  window.history.replaceState(null, '', '/?auth_success=sso')
  session = person
  const w = await open()
  expect(w.text()).toContain('Marketplace home')
  expect(window.location.hash).toBe('#products/23')
  expect(window.location.search).toBe('')
  expect(sessionStorage.getItem('marketplace.auth.returnTo')).toBeNull()
})

it('ignores a leftover SSO link on an ordinary authenticated root visit', async () => {
  // A prior failed callback may have been unable to clear storage.
  window.history.replaceState(null, '', '/')
  sessionStorage.setItem('marketplace.auth.returnTo', 'products/99')
  session = { ...person, start_domain_id: 11 }
  await open()
  expect(window.location.hash).toBe('#domains/11')
  expect(sessionStorage.getItem('marketplace.auth.returnTo')).toBeNull()
})

it('requires a verified account before using the SSO return destination', async () => {
  // The redirect marker alone grants no access and cannot affect a later local sign-in.
  mode = 'private'
  window.history.replaceState(null, '', '/?auth_success=sso')
  sessionStorage.setItem('marketplace.auth.returnTo', 'products/99')
  const w = await open()
  expect(w.find('.login-page').exists()).toBe(true)
  expect(window.location.search).toBe('')
  await w.get('#username').setValue('visitor')
  await w.get('#password').setValue('Fixture-Password9!')
  await w.get('form').trigger('submit')
  await flushAsyncViews()
  expect(window.location.hash).toBe('')
  expect(w.text()).toContain('Marketplace home')
})

it.each(['/#discover', '/#domains/11', '/products/23'])(
  'keeps explicit entry %s over a stored return and personal start page',
  async (entry) => {
    // Opening a link after authentication elsewhere is not a provider callback.
    sessionStorage.setItem('marketplace.auth.returnTo', 'products/99')
    session = { ...person, start_domain_id: 7 }
    window.history.replaceState(null, '', entry)
    await open()
    expect(window.location.pathname + window.location.hash).toBe(entry)
    expect(sessionStorage.getItem('marketplace.auth.returnTo')).toBeNull()
  },
)

it('uses the account start page when the provider destination is invalid', async () => {
  // A stored value must pass the same route validation as an explicit contribution.
  window.history.replaceState(null, '', '/?auth_success=sso')
  sessionStorage.setItem('marketplace.auth.returnTo', '../invalid')
  session = { ...person, start_domain_id: 11 }
  await open()
  expect(window.location.hash).toBe('#domains/11')
  expect(sessionStorage.getItem('marketplace.auth.returnTo')).toBeNull()
})

it('ignores a stale destination on local login after a rejected cookie at the root', async () => {
  // No explicit link is available, so the normal account landing page applies.
  window.history.replaceState(null, '', '/')
  sessionStorage.setItem('marketplace.auth.returnTo', 'products/99')
  invalidSession = true
  const w = await open()
  await w.get('#username').setValue('visitor')
  await w.get('#password').setValue('Fixture-Password9!')
  await w.get('form').trigger('submit')
  await flushAsyncViews()
  expect(w.text()).toContain('Marketplace home')
  expect(window.location.hash).toBe('')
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

it.each(['getItem', 'setItem', 'removeItem'] as const)(
  'uses the latest private link even when %s throws',
  async (operation) => {
    // An obsolete stored route or a failed write must never outrank the current local destination.
    mode = 'private'
    sessionStorage.setItem('marketplace.auth.returnTo', 'products/99')
    window.history.replaceState(null, '', '/#products/21')
    const storage = vi.spyOn(Storage.prototype, operation).mockImplementation(() => {
      throw new DOMException('Denied', 'SecurityError')
    })
    try {
      const w = await open()
      window.history.replaceState(null, '', '/#products/22')
      window.dispatchEvent(new Event('focus'))
      await flushAsyncViews()
      window.history.replaceState(null, '', '/#domains%2F11?tab=about')
      await w.get('#username').setValue('visitor')
      await w.get('#password').setValue('Fixture-Password9!')
      await w.get('form').trigger('submit')
      await flushAsyncViews()
      expect(window.location.hash).toBe('#domains/11?tab=about')
      expect(w.text()).toContain('Marketplace home')
    } finally {
      storage.mockRestore()
    }
  },
)

it('keeps an explicit contribution destination across denied writes and a new address', async () => {
  // A requested contribution is deliberate, unlike the address captured by a routine refresh.
  const w = await open()
  const storage = vi.spyOn(Storage.prototype, 'setItem').mockImplementation(() => {
    throw new DOMException('Full', 'QuotaExceededError')
  })
  try {
    requestSignIn('products/create')
    await flushAsyncViews()
    await w.get('.authentication-prompt__actions button:last-child').trigger('click')
    await flushAsyncViews()
    window.history.replaceState(null, '', '/#domains/11')
    await w.get('#username').setValue('visitor')
    await w.get('#password').setValue('Fixture-Password9!')
    await w.get('form').trigger('submit')
    await flushAsyncViews()
    expect(window.location.hash).toBe('#products/create')
  } finally {
    storage.mockRestore()
  }
})

it('does not reapply a previous private link after an invalid destination', async () => {
  // The account start page is available again when the previous destination is abandoned.
  mode = 'private'
  window.history.replaceState(null, '', '/#products/21')
  const w = await open()
  window.history.replaceState(null, '', '/#../invalid')
  window.dispatchEvent(new Event('focus'))
  await flushAsyncViews()
  expect(sessionStorage.getItem('marketplace.auth.returnTo')).toBeNull()
  window.history.replaceState(null, '', '/')
  await w.get('#username').setValue('visitor')
  await w.get('#password').setValue('Fixture-Password9!')
  await w.get('form').trigger('submit')
  await flushAsyncViews()
  expect(window.location.hash).toBe('')
})

it('keeps registration details across failed retries but clears both passwords', async () => {
  // A retry never submits a form or stores its personal details.
  mode = 'private'
  const w = await open()
  await w.get('.login-switch button').trigger('click')
  await w.get('#firstname').setValue('Test')
  await w.get('#username').setValue('reviewer')
  await w.get('#password').setValue('Fixture-Password9!')
  await w.get('#password-confirmation').setValue('Fixture-Password9!')
  failConfig = true
  window.dispatchEvent(new Event('focus'))
  await flushAsyncViews()
  await w.get('.session-unavailable button').trigger('click')
  await flushAsyncViews()
  expect(w.find('.session-unavailable').exists()).toBe(true)
  failConfig = false
  await w.get('.session-unavailable button').trigger('click')
  await flushAsyncViews()
  expect(w.get<HTMLInputElement>('#username').element.value).toBe('reviewer')
  expect(w.get<HTMLInputElement>('#firstname').element.value).toBe('Test')
  expect(w.get<HTMLInputElement>('#password').element.value).toBe('')
  expect(w.get<HTMLInputElement>('#password-confirmation').element.value).toBe('')
  expect(JSON.stringify(sessionStorage)).not.toContain('reviewer')
  expect(vi.mocked(fetch).mock.calls.some(([url]) => String(url).endsWith('/auth/register'))).toBe(
    false,
  )
})

it('cancels a background configuration read when logout starts', async () => {
  // Neither a late outage nor a stale private setting can replace the confirmed public logout.
  session = person
  const w = await open()
  rememberViewRoute('products', 'q=personal')
  const original = fetch
  let signal: AbortSignal | undefined
  let finish!: (value: Response) => void
  const pending = new Promise<Response>((resolve) => {
    finish = resolve
  })
  vi.stubGlobal(
    'fetch',
    vi.fn((input: RequestInfo | URL, init?: RequestInit) => {
      if (String(input) !== '/api/config/public') return original(input, init)
      signal = init?.signal ?? undefined
      return pending
    }),
  )
  window.dispatchEvent(new Event('focus'))
  await w.get('section button').trigger('click')
  await flushAsyncViews()
  expect(signal?.aborted).toBe(true)
  expect(viewReturnRoute('products')).toBe('products')
  finish(response({}, 503))
  await flushAsyncViews()
  expect(w.text()).toContain('Sign in / Register')
  expect(w.find('.session-unavailable').exists()).toBe(false)
})

it('verifies a late login before unlocking an interrupted session', async () => {
  // A submitted login may set the session cookie while the visitor is retrying an outage.
  mode = 'private'
  const w = await open()
  const original = fetch
  let completeLogin!: (value: Response) => void
  const login = new Promise<Response>((resolve) => {
    completeLogin = resolve
  })
  let delayRetry = false
  vi.stubGlobal(
    'fetch',
    vi.fn((input: RequestInfo | URL, init?: RequestInit) => {
      if (String(input) === '/api/auth/login') return login
      if (delayRetry && String(input) === '/api/config/public') {
        return new Promise<Response>((_, reject) => {
          init?.signal?.addEventListener('abort', () =>
            reject(new DOMException('Aborted', 'AbortError')),
          )
        })
      }
      return original(input, init)
    }),
  )
  await w.get('#username').setValue('visitor')
  await w.get('#password').setValue('Fixture-Password9!')
  await w.get('form').trigger('submit')
  failConfig = true
  window.dispatchEvent(new Event('focus'))
  await flushAsyncViews()
  failConfig = false
  delayRetry = true
  await w.get('.session-unavailable button').trigger('click')
  expect(w.get<HTMLButtonElement>('.session-unavailable button').element.disabled).toBe(true)
  session = person
  completeLogin(response(person))
  await flushAsyncViews()
  expect(w.text()).not.toContain('Marketplace home')
  expect(w.get<HTMLButtonElement>('.session-unavailable button').element.disabled).toBe(false)
  delayRetry = false
  await w.get('.session-unavailable button').trigger('click')
  await flushAsyncViews()
  expect(w.text()).toContain('Marketplace home')
})

it('retains only the history position when sign-in replaces the root with a start page', async () => {
  // A new destination must not inherit the previous account's page-specific context.
  session = { ...person, start_domain_id: 11 }
  window.history.replaceState({ marketplacePosition: 7, cdeOrigin: true }, '', '/')
  await open()
  expect(location.hash).toBe('#domains/11')
  expect(history.state).toEqual({ marketplacePosition: 7 })
})

it.each([200, 404, 503, 'offline'] as const)(
  'completes public detail logout with probe result %s',
  async (status) => {
    // Only a public record stays open after revocation. A failed probe must not look like a failed logout.
    session = person
    window.history.replaceState({ marketplacePosition: 4, cdeOrigin: true }, '', '/#products/23')
    const original = fetch
    vi.stubGlobal(
      'fetch',
      vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
        if (String(input) !== '/api/public/data-products/23') return original(input, init)
        if (status === 'offline') throw new TypeError('Failed to fetch')
        return response({}, status)
      }),
    )
    const w = await open()
    await w.get('section button').trigger('click')
    await flushAsyncViews()
    expect(w.text()).toContain('Sign in / Register')
    expect(location.hash).toBe(status === 200 ? '#products/23' : '#discover')
    if (status !== 200) expect(history.state).toEqual({ marketplacePosition: 4 })
  },
)

it('leaves a stalled public detail check after logout and ignores late success', async () => {
  // The optional catalogue lookup cannot hold the signed-out shell or replay logout.
  session = person
  window.history.replaceState({ marketplacePosition: 5 }, '', '/#products/23')
  const w = await open()
  vi.useFakeTimers({ toFake: ['setTimeout', 'clearTimeout'] })
  try {
    const original = fetch
    let finish!: (value: Response) => void
    let signal: AbortSignal | null | undefined
    const pending = new Promise<Response>((resolve) => {
      finish = resolve
    })
    const calls = vi.fn((input: RequestInfo | URL, init?: RequestInit) => {
      if (String(input) !== '/api/public/data-products/23') return original(input, init)
      signal = init?.signal
      return pending
    })
    vi.stubGlobal('fetch', calls)
    await w.get('section button').trigger('click')
    await flushAsyncViews()
    expect(signal?.aborted).toBe(false)
    await vi.advanceTimersByTimeAsync(5000)
    await flushAsyncViews()
    expect(signal?.aborted).toBe(true)
    expect(w.text()).toContain('Sign in / Register')
    expect(location.hash).toBe('#discover')
    expect(history.state).toEqual({ marketplacePosition: 5 })
    finish(response({}))
    await flushAsyncViews()
    expect(location.hash).toBe('#discover')
    expect(calls.mock.calls.filter(([url]) => String(url) === '/api/auth/logout')).toHaveLength(1)
  } finally {
    vi.useRealTimers()
  }
})

it.each([
  [6, '#products/23'],
  [5, '#search'],
] as const)(
  'keeps a newer destination at position %i on %s after logout',
  async (position, hash) => {
    // A different entry can repeat the product, or the same entry can change its URL.
    session = person
    history.replaceState({ marketplacePosition: 5 }, '', '/#products/23')
    const w = await open()
    const original = fetch
    let finish!: (value: Response) => void
    vi.stubGlobal('fetch', (input: RequestInfo | URL, init?: RequestInit) =>
      String(input) === '/api/public/data-products/23'
        ? new Promise<Response>((resolve) => {
            finish = resolve
          })
        : original(input, init),
    )
    await w.get('section button').trigger('click')
    await flushAsyncViews()
    history.replaceState({ marketplacePosition: position }, '', hash)
    finish(response({}, 404))
    await flushAsyncViews()
    expect(w.text()).toContain('Sign in / Register')
    expect(location.hash).toBe(hash)
    expect(history.state.marketplacePosition).toBe(position)
  },
)
