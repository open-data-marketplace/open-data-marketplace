import { mount } from '@vue/test-utils'
import { describe, expect, it } from 'vitest'
import UserLink from './UserLink.vue'

describe('UserLink', () => {
  it('links a known user ID to that profile', () => {
    const wrapper = mount(UserLink, {
      props: { userId: 42, displayName: 'Alex Owner', showAvatar: true },
    })

    expect(wrapper.get('a').attributes('href')).toBe('#users/42')
    expect(wrapper.get('a').attributes('aria-label')).toBe("View Alex Owner's profile")
    expect(wrapper.text()).toContain('Alex Owner')
    expect(wrapper.find('.owner-avatar').exists()).toBe(true)
  })

  it('keeps an identity static when no stable user ID is available', () => {
    const wrapper = mount(UserLink, {
      props: { userId: null, displayName: 'Unknown user' },
    })

    expect(wrapper.find('a').exists()).toBe(false)
    expect(wrapper.get('.user-link--static').text()).toBe('Unknown user')
  })
})

it('identifies agents with a robot icon and an accessible label instead of initials', () => {
  // An agent is recognizable visually and to screen readers, without implying a human profile.
  const wrapper = mount(UserLink, {
    props: { userId: 42, displayName: 'Portfolio analysis agent', showAvatar: true, isAgent: true },
  })
  expect(wrapper.find('a').exists()).toBe(false)
  expect(wrapper.get('.owner-avatar').text()).toBe('')
  expect(wrapper.find('.owner-avatar svg.lucide-bot').exists()).toBe(true)
  expect(wrapper.get('.sr-only').text()).toBe('External agent:')
  expect(wrapper.attributes('title')).toBe('External agent')
})
