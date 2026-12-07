import { mount } from '@vue/test-utils'
import { describe, expect, it } from 'vitest'
import AuthenticationRequiredPage from './AuthenticationRequiredPage.vue'

describe('authentication-required landing page', () => {
  it('explains the Marketplace benefits and emits the existing sign-in action', async () => {
    const wrapper = mount(AuthenticationRequiredPage)

    expect(wrapper.get('h1').text()).toBe('Sign in to continue')
    expect(wrapper.text()).toContain('Secure access')
    expect(wrapper.text()).toContain('Personalised experience')
    expect(wrapper.text()).toContain('Unlock value')
    await wrapper.get('.authentication-required__sign-in').trigger('click')
    expect(wrapper.emitted('signin')).toHaveLength(1)
  })

  it('opens registration only when the deployment permits new accounts', async () => {
    const wrapper = mount(AuthenticationRequiredPage, {
      props: { registrationEnabled: true },
    })

    await wrapper.get('.authentication-required__register button').trigger('click')
    expect(wrapper.emitted('register')).toHaveLength(1)

    await wrapper.setProps({ registrationEnabled: false })
    expect(wrapper.find('.authentication-required__register').exists()).toBe(false)
  })

  it('uses the Marketplace landing page leaf mask and folded photo treatment', () => {
    const wrapper = mount(AuthenticationRequiredPage)
    const photo = wrapper.get('.authentication-required__leaf image')

    expect(photo.attributes('clip-path')).toContain('photo')
    expect(wrapper.get('.authentication-required__leaf clipPath path').attributes('d')).toContain(
      'M12 286',
    )
    const fold = wrapper.get('.authentication-required__leaf linearGradient')
    expect(fold.attributes('id')).toContain('fold')
    // The folded artwork follows the active palette while the clipped photograph remains visible.
    expect(fold.findAll('stop').map((stop) => stop.attributes('stop-color'))).toEqual([
      'var(--brand-motif)',
      'var(--brand-light)',
      'var(--neutral-050)',
      'var(--brand-motif)',
    ])
  })
})
