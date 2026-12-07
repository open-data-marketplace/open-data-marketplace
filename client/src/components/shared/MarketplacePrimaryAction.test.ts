import { mount } from '@vue/test-utils'
import { describe, expect, it } from 'vitest'
import MarketplacePrimaryAction from './MarketplacePrimaryAction.vue'

describe('Marketplace page actions', () => {
  it('keeps ordinary creation controls on the neutral standard variant', () => {
    // Collection actions remain understated until the user reaches a final confirmation.
    const wrapper = mount(MarketplacePrimaryAction, { props: { label: 'Create tag' } })
    expect(wrapper.attributes('data-button-variant')).toBe('standard')
    expect(wrapper.classes()).not.toContain('create-button--primary')
  })

  it('supports an explicit final primary action without changing its behavior', async () => {
    // The primary variant keeps the same permission/loading guard and accessible name.
    const wrapper = mount(MarketplacePrimaryAction, {
      props: { label: 'Create data product', variant: 'primary' },
    })
    expect(wrapper.classes()).toContain('create-button--primary')
    await wrapper.trigger('click')
    expect(wrapper.emitted('click')).toHaveLength(1)
    await wrapper.setProps({ disabled: true })
    await wrapper.trigger('click')
    expect(wrapper.emitted('click')).toHaveLength(1)
    expect(wrapper.attributes('disabled')).toBeDefined()
    expect(wrapper.text()).toBe('Create data product')
  })
})
