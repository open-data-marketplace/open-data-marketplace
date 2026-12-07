import { mount } from '@vue/test-utils'
import { describe, expect, it } from 'vitest'
import MarketplaceBrandStatement from './MarketplaceBrandStatement.vue'

describe('MarketplaceBrandStatement', () => {
  it('shows its default brand message on one line', () => {
    const wrapper = mount(MarketplaceBrandStatement)

    expect(wrapper.get('.marketplace-brand-statement').text()).toBe('Discover trusted data')
  })
})
