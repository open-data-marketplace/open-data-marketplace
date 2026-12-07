import { flushPromises, mount } from '@vue/test-utils'
import { afterEach, describe, expect, it, vi } from 'vitest'
import AuthPage from './AuthPage.vue'
import { getAuthProviders, login, register } from '../../services/auth'
import microsoftLogo from '../../assets/branding/logos/microsoft.svg'

vi.mock('../../services/auth', () => ({
  getAuthProviders: vi.fn(),
  login: vi.fn(),
  register: vi.fn(),
}))

afterEach(() => {
  vi.resetAllMocks()
  window.history.replaceState(null, '', '/')
})

describe('authentication methods', () => {
  it('explains session recovery and keeps clearing separate from signing in', async () => {
    vi.mocked(getAuthProviders).mockResolvedValue({ local: true, microsoft: false })
    const wrapper = mount(AuthPage, {
      props: { sessionExpired: true, canClearSession: true },
      attachTo: document.body,
    })
    await flushPromises()

    // Loading the available sign-in methods leaves the recovery page unfocused.
    expect(document.activeElement).toBe(document.body)
    expect(wrapper.get('.session-notice strong').text()).toBe('Your session is no longer valid')
    expect(wrapper.get('.session-notice p').text()).toContain(
      'Sign in with the same account to keep your page and unsaved changes',
    )
    const reset = wrapper.get('.session-reset')
    expect(reset.element.closest('form')).toBeNull()
    expect(reset.attributes('aria-describedby')).toBe('expired-session-help')
    expect(reset.get('svg').attributes('aria-hidden')).toBe('true')
    expect(wrapper.get('#expired-session-help').text()).toBe(
      'Remove your expired session and start fresh',
    )
    await reset.trigger('click')
    expect(wrapper.emitted('clearSession')).toEqual([[]])
    expect(login).not.toHaveBeenCalled()
    wrapper.unmount()
  })

  it('does not offer public session clearing in a private recovery screen', async () => {
    vi.mocked(getAuthProviders).mockResolvedValue({ local: true, microsoft: false })
    const wrapper = mount(AuthPage, { props: { sessionExpired: true } })
    await flushPromises()
    expect(wrapper.find('.session-reset').exists()).toBe(false)
    expect(wrapper.get('#auth-title').text()).toBe('Sign in again')
    wrapper.unmount()
  })

  it.each([
    ['Microsoft', true, false],
    ['Google', false, true],
    ['local', false, false],
  ] as const)(
    'brands only the configured %s recovery method',
    async (_provider, microsoft, google) => {
      vi.mocked(getAuthProviders).mockResolvedValue({ local: true, microsoft, google })
      const wrapper = mount(AuthPage, { props: { sessionExpired: true } })
      await flushPromises()
      expect(wrapper.find('.sso-logo').exists()).toBe(microsoft)
      expect(wrapper.find('.login-divider').exists()).toBe(microsoft || google)
      if (microsoft) expect(wrapper.get('.sso-logo').attributes('alt')).toBe('')
      wrapper.unmount()
    },
  )

  it('shows Google sign-in when the configured OIDC provider is Google', async () => {
    // Provider metadata changes the label without exposing credentials or changing the flow.
    vi.mocked(getAuthProviders).mockResolvedValue({ local: true, microsoft: false, google: true })
    const wrapper = mount(AuthPage)
    await flushPromises()
    expect(wrapper.get('.sso-login').text()).toBe('Sign in with Google')
    expect(wrapper.find('form').exists()).toBe(true)
    expect(wrapper.find('.login-footer').exists()).toBe(false)
    wrapper.unmount()
  })

  it('opens the existing registration form when the Marketplace entry point requests it', async () => {
    vi.mocked(getAuthProviders).mockResolvedValue({ local: true, microsoft: false })
    const wrapper = mount(AuthPage, {
      props: { initialMode: 'register', registrationEnabled: true },
    })
    await flushPromises()

    expect(wrapper.get('#auth-title').text()).toBe('Create an account')
    expect(wrapper.find('#firstname').exists()).toBe(true)
    expect(wrapper.get('#password').attributes('aria-describedby')).toBe('password-requirements')
    expect(wrapper.get('#password-requirements').text()).toBe(
      'Use 12 to 128 characters with at least one uppercase letter, one lowercase letter, one digit, and one symbol (spaces do not count as symbols).',
    )
    await wrapper.get('.login-switch button').trigger('click')
    expect(wrapper.find('#password-requirements').exists()).toBe(false)
    expect(wrapper.get('#password').attributes('aria-describedby')).toBeUndefined()
    expect(wrapper.get('#password').attributes('minlength')).toBeUndefined()
    wrapper.unmount()
  })

  it('keeps registration entries after a rejection and allows a corrected retry', async () => {
    vi.mocked(getAuthProviders).mockResolvedValue({ local: true, microsoft: false })
    vi.mocked(register).mockRejectedValueOnce(
      new Error('Use 12 to 128 characters with uppercase, lowercase, a digit and a symbol.'),
    )
    const user = {
      id: 1,
      username: 'registration-reader',
      firstname: 'Test',
      lastname: 'Reader',
      email: 'reader@example.test',
      role: 'guest' as const,
      is_disabled: false,
      roles_and_responsibilities: [],
    }
    vi.mocked(register).mockResolvedValueOnce(user)
    const wrapper = mount(AuthPage, {
      props: { initialMode: 'register', registrationEnabled: true },
    })
    await flushPromises()
    await wrapper.get('#firstname').setValue('Test')
    await wrapper.get('#lastname').setValue('Reader')
    await wrapper.get('#username').setValue('registration-reader')
    await wrapper.get('#email').setValue('reader@example.test')
    await wrapper.get('#password').setValue('lowercaseonly')
    await wrapper.get('#password-confirmation').setValue('lowercaseonly')
    await wrapper.get('form').trigger('submit')
    await flushPromises()

    expect(wrapper.get('[role="alert"]').text()).toContain('Use 12 to 128 characters')
    expect(wrapper.get<HTMLInputElement>('#username').element.value).toBe('registration-reader')
    expect(wrapper.get<HTMLInputElement>('#email').element.value).toBe('reader@example.test')
    expect(wrapper.get<HTMLButtonElement>('.login-submit').element.disabled).toBe(false)
    expect(wrapper.emitted('authenticated')).toBeUndefined()

    await wrapper.get('#password').setValue('Valid-Password9!')
    await wrapper.get('#password-confirmation').setValue('Valid-Password9!')
    await wrapper.get('form').trigger('submit')
    await flushPromises()

    expect(register).toHaveBeenLastCalledWith({
      username: 'registration-reader',
      firstname: 'Test',
      lastname: 'Reader',
      email: 'reader@example.test',
      password: 'Valid-Password9!',
      password_confirmation: 'Valid-Password9!',
    })
    expect(wrapper.find('[role="alert"]').exists()).toBe(false)
    expect(wrapper.emitted('authenticated')).toEqual([[user]])
    wrapper.unmount()
  })

  it.each([
    ['local', true, false],
    ['oidc', false, true],
    ['hybrid', true, true],
  ] as const)('shows configured %s methods', async (_mode, local, microsoft) => {
    vi.mocked(getAuthProviders).mockResolvedValue({ local, microsoft })
    const wrapper = mount(AuthPage)
    expect(wrapper.text()).toContain('Loading sign-in options')
    await flushPromises()
    expect(wrapper.find('form').exists()).toBe(local)
    expect(wrapper.find('.sso-login').exists()).toBe(microsoft)
    if (microsoft) expect(wrapper.get('.sso-login').text()).toBe('Sign in with Microsoft')
    wrapper.unmount()
  })

  it.each([
    ['Microsoft-only', false, true, false, true],
    ['hybrid Microsoft', true, true, false, true],
    ['Google', false, false, true, false],
    ['Google-preferred', false, true, true, false],
  ] as const)(
    'brands the %s sign-in button with only the matching provider logo',
    async (_mode, local, microsoft, google, hasMicrosoftLogo) => {
      vi.mocked(getAuthProviders).mockResolvedValue({ local, microsoft, google })
      const wrapper = mount(AuthPage)
      await flushPromises()

      const button = wrapper.get('.sso-login')
      expect(button.find('.sso-logo').exists()).toBe(hasMicrosoftLogo)
      if (hasMicrosoftLogo) {
        expect(button.get('.sso-logo').attributes('src')).toBe(microsoftLogo)
        expect(button.get('.sso-logo').attributes('alt')).toBe('')
        expect(button.get('.sso-logo').attributes('aria-hidden')).toBe('true')
      }
      expect(button.text()).toBe(google ? 'Sign in with Google' : 'Sign in with Microsoft')
      wrapper.unmount()
    },
  )

  it('handles unavailable provider metadata and retries', async () => {
    vi.mocked(getAuthProviders).mockRejectedValueOnce(new Error('Unavailable'))
    const wrapper = mount(AuthPage)
    await flushPromises()
    expect(wrapper.text()).toContain('Sign-in options are unavailable')
    expect(wrapper.find('form').exists()).toBe(false)
    vi.mocked(getAuthProviders).mockResolvedValue({ local: false, microsoft: true })
    await wrapper.get('button.link').trigger('click')
    await flushPromises()
    expect(wrapper.find('.sso-login').exists()).toBe(true)
    wrapper.unmount()
  })

  it('displays a fixed callback error and clears its URL parameter', async () => {
    window.history.replaceState(null, '', '/?auth_error=private-provider-message#discover')
    vi.mocked(getAuthProviders).mockResolvedValue({ local: false, microsoft: true })
    const wrapper = mount(AuthPage)
    await flushPromises()
    expect(wrapper.get('[role="alert"]').text()).toContain('Single sign-on could not be completed')
    expect(wrapper.text()).not.toContain('private-provider-message')
    expect(window.location.search).toBe('')
    expect(window.location.hash).toBe('#discover')
    wrapper.unmount()
  })
})
