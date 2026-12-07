import { mount } from '@vue/test-utils'
import { afterEach, expect, it, vi } from 'vitest'
import MarketplaceFilterPanel from './MarketplaceFilterPanel.vue'
afterEach(() => vi.unstubAllGlobals())
it('discloses one mobile filter body, preserves values and returns Escape focus', async () => {
  // Closing the filter surface must retain choices without leaving focus on hidden controls.
  vi.stubGlobal('matchMedia', () => ({
    matches: true,
    addEventListener: vi.fn(),
    removeEventListener: vi.fn(),
  }))
  const wrapper = mount(MarketplaceFilterPanel, {
    props: { activeCount: 1 },
    slots: {
      default: '<input aria-label="Domain" value="Customer">',
      search: '<input aria-label="Search rules">',
      footer: '<p>12 Assets in scope</p>',
    },
    attachTo: document.body,
  })
  expect(wrapper.get('[aria-label="Search rules"]').isVisible()).toBe(true)
  expect(wrapper.get('[aria-label="Domain"]').isVisible()).toBe(false)
  expect(wrapper.get('.marketplace-filter-panel__heading').isVisible()).toBe(true)
  expect(wrapper.get('.marketplace-filter-panel__clear').isVisible()).toBe(true)
  await wrapper.get('.marketplace-filter-panel__clear').trigger('click')
  expect(wrapper.emitted('clear')).toHaveLength(1)
  expect(wrapper.get('[aria-label="Domain"]').isVisible()).toBe(false)
  expect(wrapper.get('.marketplace-filter-panel__footer').isVisible()).toBe(false)
  await wrapper.get('button').trigger('click')
  expect(wrapper.get('.marketplace-filter-panel__footer').isVisible()).toBe(true)
  const input = wrapper.get('[aria-label="Domain"]')
  ;(input.element as HTMLInputElement).focus()
  await input.trigger('keydown', { key: 'Escape' })
  expect(wrapper.get('button').attributes('aria-expanded')).toBe('false')
  expect(document.activeElement).toBe(wrapper.get('button').element)
  await wrapper.get('button').trigger('click')
  expect((input.element as HTMLInputElement).value).toBe('Customer')
  expect(wrapper.findAll('[aria-label="Domain"]')).toHaveLength(1)
  wrapper.unmount()
})

it('provides one catalogue header and delegates clearing to the page', async () => {
  // Reset availability remains a page decision while every catalogue shares the header.
  vi.stubGlobal('matchMedia', () => ({
    matches: false,
    addEventListener: vi.fn(),
    removeEventListener: vi.fn(),
  }))
  const wrapper = mount(MarketplaceFilterPanel, {
    props: { title: 'Filter rules', headingId: 'rules-filter-title', clearDisabled: true },
    slots: { default: '<select aria-label="Status"><option>All statuses</option></select>' },
  })
  expect(wrapper.get('h2').text()).toBe('Filter rules')
  expect(wrapper.get('h2').attributes('id')).toBe('rules-filter-title')
  const clear = wrapper.get('.marketplace-filter-panel__heading button')
  expect(clear.text()).toBe('Clear all')
  expect(clear.attributes('disabled')).toBeDefined()
  await clear.trigger('click')
  expect(wrapper.emitted('clear')).toBeUndefined()
  await wrapper.setProps({ clearDisabled: false })
  await clear.trigger('click')
  expect(wrapper.emitted('clear')).toHaveLength(1)
  expect(wrapper.find('.marketplace-filter-panel__footer').exists()).toBe(false)
  wrapper.unmount()
})

it('retains focus on the persistent reset action when resizing to collapsed filters', async () => {
  // Reset remains visible while resizing, so keyboard focus does not need to leave it.
  const media = { matches: false, addEventListener: vi.fn(), removeEventListener: vi.fn() }
  vi.stubGlobal('matchMedia', () => media)
  const wrapper = mount(MarketplaceFilterPanel, { attachTo: document.body })
  ;(wrapper.get('.marketplace-filter-panel__heading button').element as HTMLButtonElement).focus()
  media.matches = true
  media.addEventListener.mock.calls[0][1]()
  await wrapper.vm.$nextTick()
  await wrapper.vm.$nextTick()
  expect(document.activeElement).toBe(wrapper.get('.marketplace-filter-panel__clear').element)
  wrapper.unmount()
})

it('moves focus out of choices hidden by a narrow viewport while keeping recovery visible', async () => {
  // Collapsing choices must not leave focus hidden; the persistent header stays available.
  const media = { matches: false, addEventListener: vi.fn(), removeEventListener: vi.fn() }
  vi.stubGlobal('matchMedia', () => media)
  const wrapper = mount(MarketplaceFilterPanel, {
    slots: { default: '<input aria-label="Owner">' },
    attachTo: document.body,
  })
  ;(wrapper.get('input').element as HTMLInputElement).focus()
  media.matches = true
  media.addEventListener.mock.calls[0][1]()
  await wrapper.vm.$nextTick()
  await wrapper.vm.$nextTick()
  expect(wrapper.get('input').isVisible()).toBe(false)
  expect(document.activeElement).toBe(wrapper.get('.marketplace-filter-panel__trigger').element)
  expect(wrapper.get('.marketplace-filter-panel__clear').isVisible()).toBe(true)
  wrapper.unmount()
})

it('keeps graph controls visible in their workspace at narrow widths', () => {
  // The graph manages its own canvas layout and must not acquire a catalogue disclosure.
  vi.stubGlobal('matchMedia', () => ({
    matches: true,
    addEventListener: vi.fn(),
    removeEventListener: vi.fn(),
  }))
  const wrapper = mount(MarketplaceFilterPanel, {
    props: { disclosure: false },
    slots: { default: '<select aria-label="Direction"><option>Both</option></select>' },
  })
  expect(wrapper.find('.marketplace-filter-panel__trigger').exists()).toBe(false)
  expect(wrapper.get('[aria-label="Direction"]').isVisible()).toBe(true)
  expect(wrapper.get('h2').text()).toBe('Filters')
  wrapper.unmount()
})
