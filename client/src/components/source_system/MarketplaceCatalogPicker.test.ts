import { flushPromises, mount } from '@vue/test-utils'
import { describe, expect, it } from 'vitest'
import MarketplaceCatalogPicker from './MarketplaceCatalogPicker.vue'

describe('Marketplace catalog picker', () => {
  it('searches a large Source catalog inventory and saves a keyboard selection', async () => {
    // Search and keyboard selection operate on the domain-specific catalog options supplied by the page.
    const wrapper = mount(MarketplaceCatalogPicker, {
      attachTo: document.body,
      props: {
        label: 'Finance cross-domain catalog',
        catalogs: [
          ...Array.from({ length: 997 }, (_, index) => `catalog_${index}`),
          'finance_reporting',
          'finance_sharing',
          'risk_sharing',
        ],
        modelValue: 'risk_sharing',
        disabled: false,
      },
    })
    try {
      await wrapper.get('button').trigger('click')
      await flushPromises()
      const search = wrapper.get('input')
      expect(document.activeElement).toBe(search.element)
      await search.setValue('FINANCE')
      expect(wrapper.get('[role="status"]').text()).toContain('2 matches out of 1,000 catalogs')
      expect(wrapper.findAll('[role="option"]')).toHaveLength(2)
      await search.trigger('keydown', { key: 'ArrowDown' })
      expect(search.attributes('aria-activedescendant')).toBe(
        wrapper.findAll('[role="option"]')[1]?.attributes('id'),
      )
      await search.trigger('keydown', { key: 'Enter' })
      expect(wrapper.emitted('update:modelValue')).toEqual([['finance_sharing']])
      expect(document.activeElement).toBe(wrapper.get('button').element)
    } finally {
      wrapper.unmount()
    }
  })
  it('keeps scrollbar focus transitions open and still closes for outside clicks and keyboard focus', async () => {
    // Native scrollbar blur has no related target and must not dismiss the result list.
    const wrapper = mount(MarketplaceCatalogPicker, {
      attachTo: document.body,
      props: {
        label: 'Customer catalog',
        catalogs: ['customer_prod'],
        modelValue: null,
        disabled: false,
      },
    })
    try {
      await wrapper.get('button').trigger('click')
      await wrapper.get('input').trigger('focusout', { relatedTarget: null })
      expect(wrapper.find('[role="listbox"]').exists()).toBe(true)
      await wrapper.get('[role="listbox"]').trigger('pointerdown')
      await wrapper.get('input').trigger('focusout', { relatedTarget: document.body })
      expect(wrapper.find('[role="listbox"]').exists()).toBe(true)
      document.body.dispatchEvent(new Event('pointerdown', { bubbles: true }))
      await flushPromises()
      expect(wrapper.find('[role="listbox"]').exists()).toBe(false)
      await wrapper.get('button').trigger('click')
      await wrapper.get('input').trigger('focusout', { relatedTarget: document.body })
      expect(wrapper.find('[role="listbox"]').exists()).toBe(false)
    } finally {
      wrapper.unmount()
    }
  })
})
