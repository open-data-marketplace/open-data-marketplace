import { flushPromises, mount, type VueWrapper } from '@vue/test-utils'
import { afterEach, describe, expect, it } from 'vitest'
import MarketplaceFilterBar from './MarketplaceFilterBar.vue'

const wrappers: VueWrapper[] = []
function mountBar(tree = false) {
  const wrapper = mount(MarketplaceFilterBar, {
    attachTo: document.body,
    props: {
      id: 'catalogue',
      label: 'Search and filter catalogue',
      searchLabel: 'Search catalogue',
      placeholder: 'Search...',
      modelValue: '',
      filters: [
        {
          key: 'domain',
          mode: tree ? 'tree' : 'flat',
          label: 'Domain',
          icon: 'box',
          values: [],
          options: [
            { value: '10', label: 'Customer' },
            { value: '20', label: 'Finance' },
            ...(tree ? [{ value: '30', label: 'Belgium', parentValue: '10' }] : []),
          ],
          searchPlaceholder: 'Search domains...',
        },
        {
          key: 'type',
          label: 'Type',
          icon: 'box',
          values: [],
          options: [{ value: 'offensive', label: 'Offensive' }],
        },
      ],
    },
  })
  wrappers.push(wrapper)
  return wrapper
}

function panel() {
  return document.getElementById('catalogue-domain-panel')!
}

afterEach(() => {
  wrappers.splice(0).forEach((wrapper) => {
    const element = wrapper.element
    wrapper.unmount()
    element.remove()
  })
})

describe('MarketplaceFilterBar', () => {
  it('passes explicit tree mode while keeping ordinary filters flat and Apply-based', async () => {
    const wrapper = mountBar(true)
    await wrapper.get('#catalogue-domain-trigger').trigger('click')
    await flushPromises()
    expect(panel().querySelector('input[value="30"]')).toBeNull()
    panel().querySelector<HTMLButtonElement>('[aria-label="Expand Customer"]')!.click()
    await flushPromises()
    expect(panel().querySelector('input[value="30"]')).not.toBeNull()
    panel().querySelector<HTMLInputElement>('input[value="10"]')!.click()
    await flushPromises()
    expect(wrapper.emitted('update:filter')).toBeUndefined()
    panel().querySelector<HTMLButtonElement>('.filter-dropdown__footer .button')!.click()
    await flushPromises()
    expect(wrapper.emitted('update:filter')).toEqual([['domain', ['10', '30']]])
    await wrapper.get('#catalogue-type-trigger').trigger('click')
    await flushPromises()
    expect(document.querySelector('#catalogue-type-panel .filter-tree')).toBeNull()
    expect(document.querySelector('#catalogue-type-panel input[value="offensive"]')).not.toBeNull()
  })
  it('searches domain options and commits drafts only on Apply', async () => {
    const wrapper = mountBar()
    await wrapper.get('#catalogue-domain-trigger').trigger('click')
    await flushPromises()
    const input = panel().querySelector<HTMLInputElement>('input[type="search"]')!
    expect(document.activeElement).toBe(input)
    input.value = 'Customer'
    input.dispatchEvent(new Event('input'))
    await flushPromises()
    expect(panel().querySelectorAll('input[type="checkbox"]')).toHaveLength(1)
    panel().querySelector<HTMLInputElement>('input[type="checkbox"]')!.click()
    expect(wrapper.emitted('update:filter')).toBeUndefined()
    panel().querySelector<HTMLButtonElement>('.filter-dropdown__footer .button')!.click()
    await flushPromises()
    expect(wrapper.emitted('update:filter')).toEqual([['domain', ['10']]])
    expect(document.getElementById('catalogue-domain-panel')).toBeNull()
    expect(document.activeElement).toBe(wrapper.get('#catalogue-domain-trigger').element)
  })

  it('cancels drafts on Escape and opens only one dropdown at a time', async () => {
    const wrapper = mountBar()
    await wrapper.get('#catalogue-domain-trigger').trigger('click')
    await flushPromises()
    panel().querySelector<HTMLInputElement>('input[value="10"]')!.click()
    document.dispatchEvent(new KeyboardEvent('keydown', { key: 'Escape' }))
    await flushPromises()
    expect(wrapper.emitted('update:filter')).toBeUndefined()
    await wrapper.get('#catalogue-domain-trigger').trigger('click')
    await flushPromises()
    expect(panel().querySelector<HTMLInputElement>('input[value="10"]')!.checked).toBe(false)
    await wrapper.get('#catalogue-type-trigger').trigger('click')
    await flushPromises()
    expect(document.getElementById('catalogue-domain-panel')).toBeNull()
    expect(document.getElementById('catalogue-type-panel')).not.toBeNull()
    document.body.dispatchEvent(new Event('pointerdown', { bubbles: true }))
    await flushPromises()
    expect(document.getElementById('catalogue-type-panel')).toBeNull()
  })

  it('clears a dropdown draft and exposes the shared search and Clear all actions', async () => {
    const wrapper = mountBar()
    expect(wrapper.get('.marketplace-filter-bar__clear-all').attributes('disabled')).toBeDefined()
    await wrapper.setProps({ modelValue: 'customer' })
    await wrapper.get('button[aria-label="Clear search"]').trigger('click')
    expect(wrapper.emitted('update:modelValue')).toEqual([['']])
    await wrapper.get('#catalogue-domain-trigger').trigger('click')
    await flushPromises()
    panel().querySelector<HTMLInputElement>('input[value="10"]')!.click()
    panel().querySelector<HTMLButtonElement>('.filter-dropdown__footer .text-link')!.click()
    await flushPromises()
    expect(panel().querySelector<HTMLInputElement>('input[value="10"]')!.checked).toBe(false)
    panel().querySelector<HTMLButtonElement>('.filter-dropdown__footer .button')!.click()
    await flushPromises()
    expect(wrapper.emitted('update:filter')).toEqual([['domain', []]])
    await wrapper.get('.marketplace-filter-bar__clear-all').trigger('click')
    expect(wrapper.emitted('clear')).toEqual([[]])
  })
})
