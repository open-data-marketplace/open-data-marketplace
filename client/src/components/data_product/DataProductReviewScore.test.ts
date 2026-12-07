import { mount } from '@vue/test-utils'
import { describe, expect, it } from 'vitest'
import DataProductReviewScore from './DataProductReviewScore.vue'

describe('Data Product review score', () => {
  it.each([
    [1, 'Needs improvement', 'danger', 10],
    [3.2, 'Needs improvement', 'danger', 32],
    [3.9, 'Needs improvement', 'danger', 39],
    [4, 'Developing', 'warning', 40],
    [6.9, 'Developing', 'warning', 69],
    [7, 'Strong', 'success', 70],
    [10, 'Strong', 'success', 100],
  ] as const)(
    'displays score %s proportionally with its semantic state',
    (score, label, tone, percentage) => {
      const wrapper = mount(DataProductReviewScore, {
        props: { score, label: 'Business context review score' },
      })
      const progress = wrapper.get('[role="progressbar"]')
      expect(progress.attributes('aria-label')).toBe('Business context review score')
      expect(progress.attributes('aria-valuenow')).toBe(String(score))
      expect(progress.attributes('aria-valuemax')).toBe('10')
      expect(progress.get('span').attributes('style')).toContain(`width: ${percentage}%`)
      expect(wrapper.text()).toContain(`${score.toFixed(1)} / 10`)
      expect(wrapper.text()).toContain(label)
      expect(wrapper.classes()).toContain(`review-score--${tone}`)
    },
  )

  it.each([null, undefined, Number.NaN, Number.POSITIVE_INFINITY])(
    'shows unavailable score %s without a misleading zero or progress bar',
    (score) => {
      const wrapper = mount(DataProductReviewScore, { props: { score, label: 'Review score' } })
      expect(wrapper.text()).toBe('Not assessed')
      expect(wrapper.find('[role="progressbar"]').exists()).toBe(false)
    },
  )

  it.each([
    [-1, 0],
    [12, 100],
  ])(
    'clamps the visual progress for score %s without changing its display',
    (score, percentage) => {
      const wrapper = mount(DataProductReviewScore, { props: { score, label: 'Review score' } })
      const progress = wrapper.get('[role="progressbar"]')
      expect(progress.get('span').attributes('style')).toContain(`width: ${percentage}%`)
      expect(wrapper.text()).toContain(`${score.toFixed(1)} / 10`)
    },
  )

  it('retains the overall heading, numeric score and accessible scale', () => {
    const wrapper = mount(DataProductReviewScore, {
      props: { score: 5.4, label: 'Overall review score', variant: 'overall' },
      slots: { heading: '<h2>Agent review</h2>' },
    })
    expect(wrapper.get('h2').text()).toBe('Agent review')
    expect(wrapper.get('.review-average').text()).toBe('5.4 / 10')
    expect(wrapper.get('.review-score__scale').text()).toBe('0510')
    expect(wrapper.get('[role="progressbar"]').attributes('aria-valuetext')).toBe(
      '5.4 out of 10: Developing',
    )
  })
})
