import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { defineComponent, h, ref } from 'vue'
import { flushPromises, mount, type VueWrapper } from '@vue/test-utils'
import FilterGroupMembers from './FilterGroupMembers.vue'
import { searchGroupMemberOptions } from '../../services/sourceFilterGroups'
import type { GroupRead } from '../../services/generated/group_read'
import type { GroupMemberRead } from '../../services/generated/group_member_read'

vi.mock('../../services/sourceFilterGroups', () => ({ searchGroupMemberOptions: vi.fn() }))
const giulia: GroupMemberRead = {
  user_id: 38,
  name: 'Giulia Romano',
  is_disabled: false,
  domains: [{ kind: 'data', id: 7, name: 'Banking' }],
}
const adam: GroupMemberRead = {
  user_id: 1,
  name: 'Adam Kowalski',
  is_disabled: false,
  domains: [{ kind: 'data', id: 7, name: 'Banking' }],
}
const alicja: GroupMemberRead = {
  user_id: 2,
  name: 'Alicja Kaminska',
  is_disabled: false,
  domains: [{ kind: 'application', id: 8, name: 'Payments' }],
}
const group: GroupRead = {
  id: 4,
  source_system_id: 13,
  name: 'Banking catalogs',
  description: '',
  source_rule_key: '10000000-0000-4000-8000-000000000001',
  active: true,
  revision: 1,
  active_policy_id: null,
  author_id: 62,
  created_at: '',
  updated_at: '',
  source_rule: null,
  members: [giulia],
  scope_count: 15,
  published_version: null,
  capabilities: { administer: true, edit_policy: true, publish_policy: true, reason: '' },
}
const wrappers: VueWrapper[] = []
function render(admin = true) {
  // Parent-owned membership preserves the existing explicit Save and unsaved-changes workflow.
  const ids = ref([38])
  const save = vi.fn()
  const wrapper = mount(
    defineComponent({
      setup: () => () =>
        h(FilterGroupMembers, {
          sourceId: 13,
          group: { ...group, capabilities: { ...group.capabilities, administer: admin } },
          modelValue: ids.value,
          busy: false,
          'onUpdate:modelValue': (value) => {
            ids.value = value
          },
          onSave: save,
        }),
    }),
    { attachTo: document.body },
  )
  wrappers.push(wrapper)
  return { wrapper, ids, save }
}
beforeEach(() => {
  vi.useFakeTimers()
  vi.mocked(searchGroupMemberOptions).mockResolvedValue({ items: [giulia, adam, alicja], total: 3 })
})
afterEach(() => {
  wrappers.splice(0).forEach((wrapper) => wrapper.unmount())
  vi.useRealTimers()
  vi.clearAllMocks()
})
describe('Filter Group member picker', () => {
  it('shows member identity and real domain context, with selectable users in a searchable dropdown', async () => {
    // Current members are excluded from Add choices and domains distinguish otherwise similar people.
    const { wrapper, ids, save } = render()
    expect(wrapper.text()).toContain('Current members (1)')
    expect(wrapper.text()).toContain('Data domain · Banking')
    const input = wrapper.get('input[role="combobox"]')
    await input.trigger('focus')
    await flushPromises()
    expect(document.querySelectorAll('[role="option"]')).toHaveLength(2)
    expect(document.querySelector('[aria-label="Add Alicja Kaminska"]')?.textContent).toContain(
      'Application domain · Payments',
    )
    await input.setValue('Adam')
    await vi.advanceTimersByTimeAsync(250)
    await flushPromises()
    expect(searchGroupMemberOptions).toHaveBeenLastCalledWith(
      13,
      4,
      'Adam',
      expect.any(AbortSignal),
    )
    ;(document.querySelector('[aria-label="Add Adam Kowalski"]') as HTMLButtonElement).click()
    await flushPromises()
    expect(ids.value).toEqual([38, 1])
    expect(wrapper.text()).toContain('Current members (2)')
    expect(save).not.toHaveBeenCalled()
    await wrapper.get('button[aria-label="Remove Giulia Romano"]').trigger('click')
    await flushPromises()
    expect(ids.value).toEqual([1])
    await wrapper
      .findAll('button')
      .find((button) => button.text() === 'Save authorized users')!
      .trigger('click')
    expect(save).toHaveBeenCalledOnce()
  })
  it('supports arrow navigation, Enter selection and Escape dismissal', async () => {
    // Keyboard users add from the same options without moving focus into individual result buttons.
    const { wrapper, ids } = render()
    const input = wrapper.get('input[role="combobox"]')
    await input.trigger('focus')
    await flushPromises()
    await input.trigger('keydown', { key: 'ArrowUp' })
    await input.trigger('keydown', { key: 'Enter' })
    await flushPromises()
    expect(ids.value).toEqual([38, 2])
    await input.trigger('keydown', { key: 'Escape' })
    await flushPromises()
    expect(input.attributes('aria-expanded')).toBe('false')
  })
  it('reopens the dropdown when clicking a field already focused after Escape', async () => {
    // Keyboard dismissal must not leave a focused search field that only the chevron can reopen.
    const { wrapper } = render()
    const input = wrapper.get('input[role="combobox"]')
    await input.trigger('focus')
    await flushPromises()
    await input.trigger('keydown', { key: 'Escape' })
    await flushPromises()
    expect(input.attributes('aria-expanded')).toBe('false')
    await input.trigger('click')
    await flushPromises()
    expect(input.attributes('aria-expanded')).toBe('true')
    expect(document.querySelectorAll('[role="option"]')).toHaveLength(2)
  })
  it('closes when clicking elsewhere in the member card', async () => {
    // The whole card is not part of the dropdown; ordinary headings and actions dismiss it.
    const { wrapper, ids } = render()
    const input = wrapper.get('input')
    await input.trigger('focus')
    await flushPromises()
    await wrapper.get('h3').trigger('pointerdown')
    await flushPromises()
    expect(input.attributes('aria-expanded')).toBe('false')
    expect(ids.value).toEqual([38])
  })
  it('keeps the query on failure and recovers through Retry', async () => {
    // A failed directory lookup does not clear membership or silently present an empty success.
    vi.mocked(searchGroupMemberOptions).mockRejectedValueOnce(new Error('Unavailable'))
    const { wrapper, ids } = render()
    await wrapper.get('input').trigger('focus')
    await flushPromises()
    expect(document.querySelector('[role="alert"]')?.textContent).toContain(
      'Users could not be loaded',
    )
    ;(document.querySelector('.retry-notice button') as HTMLButtonElement).click()
    await flushPromises()
    expect(document.querySelectorAll('[role="option"]')).toHaveLength(2)
    expect(ids.value).toEqual([38])
  })
  it('shows an empty search result and keeps the current member list', async () => {
    // Unmatched searches never imply that existing authorization has been removed.
    vi.mocked(searchGroupMemberOptions).mockResolvedValue({ items: [], total: 0 })
    const { wrapper } = render()
    await wrapper.get('input').trigger('focus')
    await flushPromises()
    expect(document.querySelector('[role="listbox"]')?.textContent).toContain('No users available')
    expect(wrapper.text()).toContain('Giulia Romano')
  })
  it('keeps membership read-only for group editors', () => {
    // Explicit editor authority does not include choosing or removing other editors.
    const { wrapper } = render(false)
    expect(wrapper.text()).toContain('Giulia Romano')
    expect(wrapper.find('input').exists()).toBe(false)
    expect(wrapper.find('button').exists()).toBe(false)
    expect(searchGroupMemberOptions).not.toHaveBeenCalled()
  })
})
