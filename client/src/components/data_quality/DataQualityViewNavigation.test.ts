import { mount } from '@vue/test-utils'
import { describe, expect, it } from 'vitest'
import DataQualityViewNavigation from './DataQualityViewNavigation.vue'
import { rememberViewRoute } from '../../composables/usePersistentViewState'

describe('Data Quality view navigation', () => {
  it('retains Asset overview state but opens Checks without previous filters', async () => {
    rememberViewRoute('data-quality', 'q=orders')
    sessionStorage.setItem(
      'marketplace.view-return:data-quality/checks',
      'q=Data+is+fresh&domain=7',
    )
    const wrapper = mount(DataQualityViewNavigation, { props: { checks: false } })
    const nav = wrapper.get('nav[aria-label="Data Quality views"]')
    expect(nav.classes()).toContain('marketplace-page-navigation')
    expect(nav.attributes('data-navigation-scope')).toBe('page')
    expect(nav.get('[aria-current="page"]').attributes('href')).toBe('#data-quality?q=orders')
    await wrapper.setProps({ checks: true })
    expect(nav.get('[aria-current="page"]').attributes('href')).toBe('#data-quality/checks')
    expect(nav.findAll('[aria-current]')).toHaveLength(1)
    rememberViewRoute('data-quality/datasets', 'q=customers')
    await wrapper.setProps({ checks: false, datasets: true })
    expect(nav.get('[aria-current="page"]').attributes('href')).toBe(
      '#data-quality/datasets?q=customers',
    )
    expect(nav.findAll('a').map((link) => link.text())).toEqual([
      'Assets overview',
      'Quality checks',
      'Datasets',
    ])
    expect(nav.findAll('[aria-current]')).toHaveLength(1)
    wrapper.unmount()
    rememberViewRoute('data-quality', '')
    rememberViewRoute('data-quality/checks', '')
    rememberViewRoute('data-quality/datasets', '')
  })
})
