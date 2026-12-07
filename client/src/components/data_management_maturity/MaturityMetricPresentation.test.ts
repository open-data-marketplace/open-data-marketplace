import { mount } from '@vue/test-utils'
import { describe, expect, it } from 'vitest'
import type { KPIDefinition } from '../../services/generated/kpidefinition'
import type { Metric } from '../../services/generated/metric'
import MaturityMetricCard from './MaturityMetricCard.vue'
import MaturityMetricCell from './MaturityMetricCell.vue'
const definition: KPIDefinition = {
  key: 'approved_cdes',
  definition_version: '1.0.0',
  label: 'Approved CDEs',
  description: 'Approval',
  entity_type: 'critical_data_element',
  classification: 'progress',
  desired_direction: 'higher_is_better',
  numerator_explanation: 'Approved',
  denominator_explanation: 'Eligible',
  domain_attribution: 'Direct',
  caveats: [],
  drilldown_supported: true,
}
const makeMetric = (percentage: number): Metric => ({
  kpi_key: 'approved_cdes',
  definition_version: '1.0.0',
  percentage,
  numerator: percentage,
  denominator: 100,
  percentage_status: 'available',
})
describe('consistent maturity metric presentation', () => {
  it.each([
    [95, 'good'],
    [70, 'watch'],
    [50, 'attention'],
  ] as const)(
    'matches cards, cells, progress and both display modes at %s',
    async (percentage, status) => {
      const metric = makeMetric(percentage)
      const card = mount(MaturityMetricCard, {
        props: { definition, metric, title: 'Approved CDEs', icon: 'critical_data_element' },
      })
      const cell = mount(MaturityMetricCell, {
        props: {
          metric,
          kpiKey: 'approved_cdes',
          label: 'Approved CDEs',
          scope: 'Customer',
          mode: 'counts',
        },
      })
      for (const wrapper of [card, cell]) {
        expect(wrapper.attributes('data-status')).toBe(status)
        expect(wrapper.get('[role="progressbar"]').classes()).toContain(
          `maturity-status--${status}`,
        )
        expect(wrapper.get('button').attributes('aria-label')).toContain('90%')
      }
      await cell.setProps({ mode: 'percentages' })
      expect(cell.attributes('data-status')).toBe(status)
      await cell.get('button').trigger('click')
      expect(cell.emitted('drilldown')).toHaveLength(1)
      await card.trigger('click')
      expect(card.emitted('drilldown')).toHaveLength(1)
      card.unmount()
      cell.unmount()
    },
  )
  it('renders empty and unavailable metrics neutrally without a fill or a misleading good badge', () => {
    for (const [metric, status] of [
      [undefined, 'unavailable'],
      [{ ...makeMetric(0), percentage: null }, 'unavailable'],
      [{ ...makeMetric(0), percentage: NaN }, 'unavailable'],
      [
        {
          ...makeMetric(0),
          denominator: 0,
          percentage: null,
          percentage_status: 'not_applicable',
        },
        'not-applicable',
      ],
    ] as const) {
      const cell = mount(MaturityMetricCell, {
        props: { metric, kpiKey: 'approved_cdes', label: 'CDEs', scope: 'Summary', mode: 'counts' },
      })
      expect(cell.attributes('data-status')).toBe(status)
      expect(cell.find('[role="progressbar"]').exists()).toBe(false)
      expect(cell.get('button').attributes('disabled')).toBeDefined()
      const card = mount(MaturityMetricCard, {
        props: { definition, metric, title: 'Approved CDEs', icon: 'critical_data_element' },
      })
      expect(card.attributes('data-status')).toBe(status)
      expect(card.find('[role="progressbar"]').exists()).toBe(false)
      expect(card.attributes('disabled')).toBeDefined()
      expect(card.text()).toContain(status === 'not-applicable' ? 'Not applicable' : 'Unavailable')
      card.unmount()
      cell.unmount()
    }
  })
  it('shows zero gaps with eligible records as good without enabling an empty drilldown', () => {
    const cell = mount(MaturityMetricCell, {
      props: {
        metric: { ...makeMetric(0), kpi_key: 'data_assets_without_description' },
        kpiKey: 'data_assets_without_description',
        label: 'Descriptions',
        scope: 'Customer',
        mode: 'counts',
      },
    })
    expect(cell.attributes('data-status')).toBe('good')
    expect(cell.get('button').attributes('disabled')).toBeDefined()
    expect(cell.text()).toContain('Good')
    cell.unmount()
  })
})
