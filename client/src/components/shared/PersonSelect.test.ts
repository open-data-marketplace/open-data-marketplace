import { enableAutoUnmount, flushPromises, mount } from '@vue/test-utils'
import { afterEach, describe, expect, it, vi } from 'vitest'
import PersonSelect from './PersonSelect.vue'

enableAutoUnmount(afterEach)
const person = { id: 7, display_name: 'Zoë Owner', email: 'zoe@example.test' }
describe('PersonSelect recovery', () => {
  it('retains a failed query across close/reopen, retries without edits and returns keyboard focus', async () => {
    // The owner chooser must recover without asking the author to change the intended person's name.
    let complete!: (value: (typeof person)[]) => void
    const search = vi
      .fn()
      .mockRejectedValueOnce(new Error('Unavailable'))
      .mockImplementationOnce(
        () =>
          new Promise((resolve) => {
            complete = resolve
          }),
      )
    const wrapper = mount(PersonSelect, {
      attachTo: document.body,
      props: { id: 'owner', label: 'Owner', modelValue: null, search, searchOnMount: false },
    })
    const input = wrapper.get('input')
    await input.setValue('Zoë & Co')
    await new Promise((resolve) => setTimeout(resolve, 220))
    await flushPromises()
    expect(wrapper.get('[role=alert]').text()).toContain('Your search is kept')
    await input.trigger('keydown', { key: 'Escape' })
    await input.trigger('focus')
    expect(search).toHaveBeenCalledTimes(1)
    await wrapper.get('.retry-notice button').trigger('click')
    expect(search.mock.calls.map(([query]) => query)).toEqual(['Zoë & Co', 'Zoë & Co'])
    expect(wrapper.get('.retry-notice button').attributes('disabled')).toBeDefined()
    expect(wrapper.get('input').element.value).toBe('Zoë & Co')
    complete([person])
    await flushPromises()
    expect(wrapper.find('[role=alert]').exists()).toBe(false)
    expect(wrapper.get('[role=option]').text()).toContain('Zoë Owner')
    expect(document.activeElement).toBe(input.element)
    await input.trigger('keydown', { key: 'Enter' })
    expect(wrapper.emitted('update:modelValue')?.[0]).toEqual([person])
  })
  it('does not present a successful empty search as a failed request', async () => {
    // An empty directory response has no retry error and does not change the selected model.
    const wrapper = mount(PersonSelect, {
      props: { id: 'owner', label: 'Owner', modelValue: null, search: vi.fn(async () => []) },
    })
    await flushPromises()
    expect(wrapper.text()).toContain('No users available')
    expect(wrapper.find('.retry-notice').exists()).toBe(false)
    expect(wrapper.emitted('update:modelValue')).toBeUndefined()
  })
})

it('exposes required selection on the actual combobox', () => {
  // Typing a name is not a committed required person selection.
  const wrapper = mount(PersonSelect, {
    props: {
      id: 'required-person',
      label: 'User',
      modelValue: null,
      search: async () => [],
      required: true,
      searchOnMount: false,
    },
  })
  expect(wrapper.get('[role="combobox"]').attributes('aria-required')).toBe('true')
  wrapper.unmount()
})

it('retains required/error context for a committed person and after clearing', async () => {
  // A selected person is distinct from search text, and clearing restores the required combobox.
  const wrapper = mount(PersonSelect, {
    props: {
      id: 'selection',
      label: 'User',
      modelValue: person,
      search: async () => [],
      required: true,
      fieldError: 'Review selection',
      searchOnMount: false,
    },
  })
  expect(wrapper.get('[role="group"]').attributes('aria-label')).toBe('User (required)')
  expect(wrapper.get('[role="group"]').attributes('aria-describedby')).toContain('selection-error')
  await wrapper.get('button').trigger('click')
  await wrapper.setProps({ modelValue: null })
  expect(wrapper.get('[role="combobox"]').attributes('aria-required')).toBe('true')
})
