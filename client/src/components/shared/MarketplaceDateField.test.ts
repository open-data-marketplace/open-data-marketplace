import { defineComponent, ref } from 'vue'
import { enableAutoUnmount, flushPromises, mount } from '@vue/test-utils'
import { afterEach, describe, expect, it } from 'vitest'
import MarketplaceDateField from './MarketplaceDateField.vue'

enableAutoUnmount(afterEach)

describe('MarketplaceDateField', () => {
  it('selects a local calendar date with keyboard navigation and closes on Escape', async () => {
    // Date-range choices must keep the selected calendar day independent of UTC offsets.
    const wrapper = mount(
      defineComponent({
        components: { MarketplaceDateField },
        setup() {
          return { date: ref('2026-10-28') }
        },
        template: '<MarketplaceDateField id="from-date" v-model="date" label="From" />',
      }),
      { attachTo: document.body },
    )
    await wrapper.get('button').trigger('click')
    await flushPromises()
    expect(document.querySelector('[role="dialog"]')).not.toBeNull()
    const selected = document.querySelector<HTMLButtonElement>('[data-date="2026-10-28"]')!
    expect(document.activeElement).toBe(selected)
    selected.dispatchEvent(new KeyboardEvent('keydown', { key: 'ArrowRight', bubbles: true }))
    await flushPromises()
    const nextDay = document.querySelector<HTMLButtonElement>('[data-date="2026-10-29"]')!
    expect(document.activeElement).toBe(nextDay)
    nextDay.click()
    await flushPromises()
    expect(wrapper.vm.date).toBe('2026-10-29')
    expect(document.querySelector('[role="dialog"]')).toBeNull()
    await wrapper.get('button').trigger('click')
    await flushPromises()
    document.dispatchEvent(new KeyboardEvent('keydown', { key: 'Escape', bubbles: true }))
    await flushPromises()
    expect(document.querySelector('[role="dialog"]')).toBeNull()
  })
})
