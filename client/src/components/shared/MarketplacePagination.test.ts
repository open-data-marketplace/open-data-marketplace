import { mount } from '@vue/test-utils'
import { describe, expect, it } from 'vitest'
import MarketplacePagination from './MarketplacePagination.vue'

const base = {
  offset: 0,
  count: 12,
  total: 120,
  pageSize: 12,
  singular: 'source system',
  plural: 'source systems',
  loading: false,
}

describe('MarketplacePagination', () => {
  it.each([
    [0, ['1', '2', '3', '4', '5', '10']],
    [36, ['1', '2', '3', '4', '5', '10']],
    [48, ['1', '4', '5', '6', '10']],
    [108, ['1', '6', '7', '8', '9', '10']],
  ])('shows bounded page controls at offset %s', (offset, expected) => {
    const wrapper = mount(MarketplacePagination, { props: { ...base, offset } })
    expect(wrapper.findAll('[aria-label^="Page "]').map((button) => button.text())).toEqual(
      expected,
    )
    expect(wrapper.get('[aria-current="page"]').text()).toBe(String(offset / 12 + 1))
    wrapper.unmount()
  })

  it('announces empty and single results without redundant page navigation', async () => {
    const wrapper = mount(MarketplacePagination, {
      props: { ...base, count: 0, total: 0, hideSinglePage: true },
    })
    expect(wrapper.get('[aria-live="polite"]').text()).toBe('Showing 0–0 of 0 source systems')
    expect(wrapper.find('nav').exists()).toBe(false)
    await wrapper.setProps({ count: 1, total: 1 })
    expect(wrapper.text()).toContain('Showing 1–1 of 1 source system')
    expect(wrapper.find('nav').exists()).toBe(false)
    await wrapper.setProps({ count: 12, total: 13 })
    await wrapper.get('button:last-child').trigger('click')
    expect(wrapper.emitted('page')).toEqual([[2]])
    wrapper.unmount()
  })

  it('disables all controls during loading and emits page changes otherwise', async () => {
    const wrapper = mount(MarketplacePagination, { props: { ...base, loading: true } })
    expect(
      wrapper.findAll('button').every((button) => button.attributes('disabled') !== undefined),
    ).toBe(true)
    await wrapper.setProps({ loading: false })
    expect(wrapper.get('button').attributes('disabled')).toBeDefined()
    await wrapper.get('[aria-label="Page 2"]').trigger('click')
    expect(wrapper.emitted('page')).toEqual([[2]])
    await wrapper.setProps({ offset: 108, count: 1, total: 109 })
    expect(wrapper.text()).toContain('Showing 109–109 of 109 source systems')
    expect(wrapper.findAll('button').slice(-1)[0]?.attributes('disabled')).toBeDefined()
    wrapper.unmount()
  })
})
