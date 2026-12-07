import { flushPromises, shallowMount } from '@vue/test-utils'
import { afterEach, describe, expect, it, vi } from 'vitest'
import WelcomePage from './WelcomePage.vue'
import type { User } from '../../services/auth'

const user: User = {
  id: 7,
  username: 'emma.vandijk',
  firstname: 'Emma',
  lastname: 'van Dijk',
  email: 'emma@example.test',
  role: 'guest',
  is_disabled: false,
  roles_and_responsibilities: [],
}

function mockProviders(local: boolean) {
  // Match deployment metadata while keeping catalogue and queue data outside this account test.
  const fetch = vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
    const url = String(input)
    if (url.endsWith('/auth/providers'))
      return Response.json({ local, microsoft: !local, google: false })
    if (url.endsWith('/my-tasks/count')) return Response.json({ count: 0 })
    if (init?.method === 'PUT') return Response.json(user)
    return Response.json({ ready: false })
  })
  vi.stubGlobal('fetch', fetch)
  return fetch
}

function mountShell(account: User | undefined = user) {
  // Keep the real credential editor inside the shell, while unrelated catalogue pages stay shallow.
  window.history.replaceState(null, '', '#sections')
  return shallowMount(WelcomePage, {
    props: { user: account },
    attachTo: document.body,
    global: { stubs: { PasswordChangePopover: false } },
  })
}

afterEach(() => {
  // Provider outcomes from one deployment never affect another scenario.
  vi.unstubAllGlobals()
})

describe('Navbar password change', () => {
  it('places the action directly below the username and opens the real popup without navigating', async () => {
    const fetch = mockProviders(true)
    const shell = mountShell()
    try {
      await flushPromises()
      const action = shell.get('.profile-password-action')
      expect(shell.find('.account-entry').exists()).toBe(false)
      expect(action.element.previousElementSibling?.textContent).toBe('emma.vandijk')
      shell.get<HTMLDetailsElement>('.profile-menu').element.open = true
      await action.trigger('click')
      await vi.waitFor(() => {
        expect(shell.find('[role="dialog"][aria-modal="false"]:not([hidden])').exists()).toBe(true)
      })
      expect(shell.get<HTMLDetailsElement>('.profile-menu').element.open).toBe(false)
      expect(window.location.hash).toBe('#sections')
      const dialog = shell.get('[role="dialog"][aria-modal="false"]')
      expect(document.activeElement).toBe(dialog.get('[name="current_password"]').element)
      await dialog.get('[name="current_password"]').setValue('Current-Password9!')
      await dialog.get('[name="password"]').setValue('Replacement-Password9!')
      await dialog.get('[name="password_confirmation"]').setValue('Replacement-Password9!')
      await dialog.get('form').trigger('submit')
      await flushPromises()
      const write = fetch.mock.calls.find(([, init]) => init?.method === 'PUT')
      expect(write?.[0]).toBe('/api/users/7')
      expect(JSON.parse(String(write?.[1]?.body))).toEqual({
        username: user.username,
        email: user.email,
        current_password: 'Current-Password9!',
        password: 'Replacement-Password9!',
      })
      expect(shell.emitted('updated')).toEqual([[user]])
      await dialog.get('[data-password-done]').trigger('click')
      expect(document.activeElement).toBe(shell.get('.profile-menu summary').element)
    } finally {
      shell.unmount()
    }
  })

  it('omits the action entirely for SSO-only deployments', async () => {
    // A provider-only account menu has no disabled password row or placeholder.
    mockProviders(false)
    const shell = mountShell()
    try {
      await flushPromises()
      expect(shell.find('.profile-password-action').exists()).toBe(false)
      expect(shell.find('[role="dialog"][aria-modal="false"]').exists()).toBe(false)
      expect(shell.get('.profile-panel').text()).toContain('emma.vandijk')
    } finally {
      shell.unmount()
    }
  })

  it('does not advertise a password change when provider availability cannot be read', async () => {
    // Failure to load deployment metadata cannot accidentally enable a local credential action.
    vi.stubGlobal(
      'fetch',
      vi.fn(async () => Response.json({ detail: 'Unavailable' }, { status: 503 })),
    )
    const shell = mountShell()
    try {
      await flushPromises()
      expect(shell.find('.profile-password-action').exists()).toBe(false)
    } finally {
      shell.unmount()
    }
  })

  it('closes the credential draft when navigating to another page', async () => {
    // Account form drafts never leak into a later route's overlay state.
    mockProviders(true)
    const shell = mountShell()
    try {
      await flushPromises()
      await shell.get('.profile-password-action').trigger('click')
      await vi.waitFor(() => {
        expect(shell.find('[role="dialog"][aria-modal="false"]:not([hidden])').exists()).toBe(true)
      })
      await shell.get('[name="current_password"]').setValue('Current-Password9!')
      window.history.replaceState({ marketplacePosition: 1 }, '', '#products')
      window.dispatchEvent(new PopStateEvent('popstate'))
      await flushPromises()
      expect(shell.get('[role="dialog"][aria-modal="false"]').attributes('hidden')).toBeDefined()
      expect((shell.get('[name="current_password"]').element as HTMLInputElement).value).toBe('')
    } finally {
      shell.unmount()
    }
  })

  it('ignores stale provider metadata after the user signs out', async () => {
    // A late local-provider response must not expose account actions in an anonymous shell.
    let resolve!: (response: Response) => void
    vi.stubGlobal(
      'fetch',
      vi.fn(async (input: RequestInfo | URL) =>
        String(input).endsWith('/auth/providers')
          ? new Promise<Response>((done) => {
              resolve = done
            })
          : Response.json({ ready: false }),
      ),
    )
    const shell = mountShell()
    try {
      await shell.setProps({ user: undefined })
      resolve(Response.json({ local: true, microsoft: false }))
      await flushPromises()
      expect(shell.find('.profile-password-action').exists()).toBe(false)
      expect(shell.find('.profile-menu').exists()).toBe(false)
    } finally {
      shell.unmount()
    }
  })
})
