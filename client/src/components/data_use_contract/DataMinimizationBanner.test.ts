import { mount } from '@vue/test-utils'
import { describe, expect, it } from 'vitest'
import DataMinimizationBanner from './DataMinimizationBanner.vue'

describe('Data minimization guidance', () => {
  it('explains minimization with live text and the currently implemented owner review', () => {
    // Risk depends on output sensitivity, not request breadth or an additional review route.
    const wrapper = mount(DataMinimizationBanner)
    expect(wrapper.findAll('h2').map((heading) => heading.text())).toEqual([
      'Request only the data you need',
      'How your request is reviewed',
    ])
    expect(wrapper.text()).toContain(
      'Include only the tables, columns, and rows your activity needs. Mask sensitive values where possible.',
    )
    expect(wrapper.text()).toContain(
      'A smaller request reduces the risk of data leakage and can help you get approval sooner.',
    )
    expect(wrapper.text()).toContain(
      'Data Product Owners review each request. Including unmasked sensitive data can raise the risk score.',
    )
    expect(wrapper.text()).not.toContain('require additional review')
    expect(wrapper.find('button, input, a, img').exists()).toBe(false)
    expect(wrapper.findAll('svg').every((icon) => icon.attributes('aria-hidden') === 'true')).toBe(
      true,
    )
  })
})
