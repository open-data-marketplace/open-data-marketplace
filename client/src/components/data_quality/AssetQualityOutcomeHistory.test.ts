import { mount } from '@vue/test-utils'
import { describe, expect, it } from 'vitest'
import AssetQualityOutcomeHistory from './AssetQualityOutcomeHistory.vue'

describe('Daily observed quality outcomes', () => {
  it('keeps unobserved days neutral and reports actual failures and technical errors independently', async () => {
    const wrapper = mount(AssetQualityOutcomeHistory, {
      props: {
        points: [
          {
            date: '2026-11-20',
            passed_checks: 0,
            warned_checks: 0,
            failed_checks: 0,
            error_checks: 0,
            missing_checks: 0,
          },
          {
            date: '2026-11-21',
            passed_checks: 2,
            warned_checks: 1,
            failed_checks: 1,
            error_checks: 1,
            missing_checks: 1,
          },
        ],
      },
    })
    const days = wrapper.findAll('g')
    expect(days[0].attributes('aria-label')).toContain('No scan / result observed')
    expect(days[0].get('.quality-outcome-history__pass').attributes('height')).toBe('0')
    expect(days[0].find('.quality-outcome-history__no-scan').exists()).toBe(true)
    await days[1].trigger('focus')
    expect(wrapper.get('[role="status"]').text()).toContain('1 Technical error')
    expect(wrapper.get('[role="status"]').text()).toContain('1 Failed')
    expect(wrapper.findAll('.quality-outcome-history__error').length).toBeGreaterThan(0)
  })
  it('does not draw a successful history when no results were observed', () => {
    const wrapper = mount(AssetQualityOutcomeHistory, { props: { points: [] } })
    expect(wrapper.text()).toContain('No quality results observed')
    expect(wrapper.find('svg').exists()).toBe(false)
  })
})
