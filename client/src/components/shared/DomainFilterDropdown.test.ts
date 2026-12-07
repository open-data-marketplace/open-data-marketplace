import { flushPromises, mount } from '@vue/test-utils'
import { afterEach, expect, it } from 'vitest'
import DomainFilterDropdown from './DomainFilterDropdown.vue'

const options = [
  { value: '1', label: 'Commercial' },
  { value: '2', label: 'Insurance', parentValue: '1' },
  { value: '3', label: 'Accounting', parentValue: '2' },
]
afterEach(() => {
  document.body.innerHTML = ''
})

it('combines exact Domains immediately without selecting descendants or losing ancestor search context', async () => {
  // Exact-scope catalogues use checkboxes but do not acquire branch-selection rules.
  const wrapper = mount(DomainFilterDropdown, {
    props: { id: 'domain', options, modelValue: [] },
    attachTo: document.body,
    global: { stubs: { Teleport: true } },
  })
  await wrapper.get('#domain-trigger').trigger('click')
  await wrapper.get('input[value="1"]').setValue(true)
  expect(wrapper.emitted('update:modelValue')?.slice(-1)[0]).toEqual([['1']])
  expect(wrapper.get('#domain-trigger').attributes('aria-expanded')).toBe('true')
  await wrapper.setProps({ modelValue: ['1'] })
  await wrapper.get('#domain-search').setValue('Accounting')
  expect(wrapper.get('.filter-tree').text()).toContain('Commercial')
  expect(wrapper.get('.filter-tree').text()).toContain('Insurance')
  await wrapper.get('input[value="3"]').setValue(true)
  expect(wrapper.emitted('update:modelValue')?.slice(-1)[0]).toEqual([['1', '3']])
  await wrapper.setProps({ modelValue: ['1', '3'] })
  expect(wrapper.get('#domain-trigger').text()).toBe('Selected domains · 2')
  await wrapper.get('.filter-dropdown__footer button').trigger('click')
  expect(wrapper.emitted('update:modelValue')?.slice(-1)[0]).toEqual([[]])
  await wrapper.setProps({ modelValue: [] })
  expect(wrapper.get('#domain-trigger').text()).toBe('All domains')
  document.dispatchEvent(new KeyboardEvent('keydown', { key: 'Escape', cancelable: true }))
  await flushPromises()
  expect(wrapper.get('#domain-trigger').attributes('aria-expanded')).toBe('false')
  expect(document.activeElement).toBe(wrapper.get('#domain-trigger').element)
  wrapper.unmount()
})

it('keeps whole-branch selection provisional until Apply and discards a dismissed draft', async () => {
  // Catalogue filter bars preserve both descendant selection and their explicit apply boundary.
  const wrapper = mount(DomainFilterDropdown, {
    props: { id: 'branch', options, modelValue: [], immediate: false, selectionMode: 'multiple' },
    attachTo: document.body,
    global: { stubs: { Teleport: true } },
  })
  await wrapper.get('#branch-trigger').trigger('click')
  await wrapper.get('input[value="1"]').setValue(true)
  expect(wrapper.emitted('update:modelValue')).toBeUndefined()
  document.dispatchEvent(new KeyboardEvent('keydown', { key: 'Escape', cancelable: true }))
  await flushPromises()
  await wrapper.get('#branch-trigger').trigger('click')
  expect((wrapper.get('input[value="1"]').element as HTMLInputElement).checked).toBe(false)
  await wrapper.get('input[value="1"]').setValue(true)
  await wrapper.get('.filter-dropdown__footer .button').trigger('click')
  expect(wrapper.emitted('update:modelValue')).toEqual([[['1', '2', '3']]])
  wrapper.unmount()
})
