import { ref } from 'vue'
import { flushPromises, mount } from '@vue/test-utils'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import * as api from '../../services/dataQuality'
import type {
  DataQualityCheckPage,
  DataQualityCheckRead,
  DataQualityResultRead,
} from '../../services/dataQuality'
import DataQualityChecksInventory from './DataQualityChecksInventory.vue'
import CheckMeasurementTrend from './CheckMeasurementTrend.vue'
import AssetQualityCheckDialog from './AssetQualityCheckDialog.vue'
import DataQualityViewNavigation from './DataQualityViewNavigation.vue'
import { scoreDetails } from './scorePopoverFixtures'
import { chooseSelectOption } from '../../testUtils'

vi.mock('../../services/dataQuality', async (original) => ({
  ...(await original<typeof import('../../services/dataQuality')>()),
  getQualityChecks: vi.fn(),
  getCheckTrends: vi.fn(),
  getCheckResultHistory: vi.fn(),
  getCheckHistoryInPeriod: vi.fn(),
}))
vi.mock('../../composables/useDataQualityFilterOptions', () => ({
  useDataQualityFilterOptions: () => ({
    assetTypes: ref([{ id: 1, name: 'Table' }]),
    domains: ref([{ id: 7, name: 'Customer' }]),
    sourceSystems: ref([{ id: 2, name: 'CRM' }]),
    optionsError: ref(''),
    loadOptions: vi.fn(),
  }),
}))
const firstResult = scoreDetails().checks[0].result!
const results: DataQualityResultRead[] = [0, 1, 2].map((index) => ({
  ...firstResult,
  id: index + 10,
  executed_at: `2026-10-${25 + index}T08:00:00Z`,
  measured_value: String(91 + index),
  execution_status: 'completed',
  execution_reference: `Run ${index}`,
}))
const check: DataQualityCheckRead = {
  id: 1,
  name: 'Customer ID completeness',
  asset_id: 5,
  description: 'Every customer needs an ID.',
  check_type: 'completeness',
  provider: 'soda',
  external_instance: null,
  external_check_id: null,
  external_url: 'https://quality.example/check',
  definition: 'missing_count(customer_id) = 0',
  severity: 'critical',
  weight: '1',
  status: 'active',
  freshness_interval_hours: 24,
  created_at: '2026-10-25T08:00:00',
  updated_at: '2026-10-25T08:00:00',
  current_outcome: 'fail',
  latest_result: firstResult,
  asset_qualified_name: 'CRM.customer',
  asset: {
    ...scoreDetails().asset,
    name: 'Customer master',
    data_domain_id: 7,
    data_domain_name: 'Customer',
  },
}
const inventory = (changes: Partial<DataQualityCheckPage> = {}): DataQualityCheckPage => ({
  items: [check],
  total: 1,
  offset: 0,
  limit: 25,
  check_types: ['completeness', 'validity'],
  summary: {
    active_checks: 5,
    passed_checks: 1,
    warned_checks: 1,
    failed_checks: 1,
    error_checks: 1,
    missing_checks: 1,
  },
  ...changes,
})
const wrappers: ReturnType<typeof mount>[] = []
function open() {
  const wrapper = mount(DataQualityChecksInventory, { attachTo: document.body })
  wrappers.push(wrapper)
  return wrapper
}
beforeEach(() => {
  window.history.replaceState(null, '', '#data-quality/checks')
  sessionStorage.clear()
  vi.mocked(api.getQualityChecks).mockReset().mockResolvedValue(inventory())
  vi.mocked(api.getCheckTrends)
    .mockReset()
    .mockResolvedValue({ days: 30, items: [{ check_id: 1, points: results }] })
  vi.mocked(api.getCheckResultHistory)
    .mockReset()
    .mockResolvedValue({ items: results, total: 12, offset: 0, limit: 10 })
  vi.mocked(api.getCheckHistoryInPeriod)
    .mockReset()
    .mockResolvedValue({ items: results, total: 3, offset: 0, limit: 10 })
})
afterEach(() => {
  wrappers.forEach((wrapper) => wrapper.unmount())
  wrappers.length = 0
  vi.useRealTimers()
  vi.unstubAllGlobals()
})

describe('Check-centric quality inventory', () => {
  it('renders actual check metadata, reconciled check KPIs, canonical outcomes and one batched trend request', async () => {
    const wrapper = open()
    await flushPromises()
    expect(api.getQualityChecks).toHaveBeenCalledWith(
      expect.objectContaining({
        status: 'active',
        sortBy: 'last_execution_at',
        sortDirection: 'desc',
      }),
    )
    expect(wrapper.get('[aria-label="Quality Checks summary"]').text()).toContain(
      '2 errors / not evaluated',
    )
    expect(wrapper.findAll('.data-quality__metric strong').map((item) => item.text())).toEqual([
      '5',
      '1',
      '1',
      '1',
    ])
    expect(wrapper.get('tbody').text()).toContain('Customer ID completeness')
    expect(wrapper.get('tbody').text()).toContain('Fail')
    expect(wrapper.get('tbody').text()).toContain('91.2%')
    expect(wrapper.get('tbody').text()).toContain('Minimum 95')
    expect(wrapper.get('a[href="#assets/5?tab=data-quality"]').text()).toBe('Customer master')
    expect(wrapper.findComponent(CheckMeasurementTrend).exists()).toBe(true)
    expect(api.getCheckTrends).toHaveBeenCalledExactlyOnceWith([1])
  })

  it('combines server filters, synchronizes KPI toggles, and clears without losing sort', async () => {
    window.history.replaceState(null, '', '#data-quality/checks?q=accuracy&sort=name&direction=asc')
    const wrapper = open()
    await flushPromises()
    await chooseSelectOption(wrapper, 'checks-domain', 'Customer')
    for (const [id, value] of [
      ['checks-source', '2'],
      ['checks-type', '1'],
      ['checks-kind', 'completeness'],
      ['checks-severity', 'critical'],
    ]) {
      await wrapper.get(`#${id}`).setValue(value)
    }
    await wrapper.get('.data-quality__metric--critical').trigger('click')
    await flushPromises()
    expect(api.getQualityChecks).toHaveBeenLastCalledWith(
      expect.objectContaining({
        dataDomainId: 7,
        sourceSystemId: 2,
        assetTypeId: 1,
        checkType: 'completeness',
        severity: 'critical',
        outcome: 'fail',
        offset: 0,
      }),
    )
    expect(wrapper.get<HTMLSelectElement>('#checks-outcome').element.value).toBe('fail')
    expect(window.location.hash).toContain('domain=7')
    await wrapper.get('.data-quality__metric--critical').trigger('click')
    expect(wrapper.get<HTMLSelectElement>('#checks-outcome').element.value).toBe('')
    await wrapper.get('.marketplace-filter-panel__heading button').trigger('click')
    await flushPromises()
    expect(api.getQualityChecks).toHaveBeenLastCalledWith(
      expect.objectContaining({
        dataDomainId: undefined,
        sourceSystemId: undefined,
        outcome: undefined,
        search: 'accuracy',
        sortBy: 'name',
        sortDirection: 'asc',
      }),
    )
    expect(new URLSearchParams(window.location.hash.split('?')[1]).get('q')).toBe('accuracy')
    expect(wrapper.get<HTMLInputElement>('#checks-search').element.value).toBe('accuracy')
  })

  it('debounces search and applies sorting and pagination before the server page', async () => {
    vi.mocked(api.getQualityChecks).mockResolvedValue(inventory({ total: 60 }))
    const wrapper = open()
    await flushPromises()
    await wrapper.get('.data-quality__pagination button:last-child').trigger('click')
    await flushPromises()
    expect(api.getQualityChecks).toHaveBeenLastCalledWith(expect.objectContaining({ offset: 25 }))
    await wrapper.get('th button').trigger('click')
    await flushPromises()
    expect(api.getQualityChecks).toHaveBeenLastCalledWith(
      expect.objectContaining({ offset: 0, sortBy: 'name', sortDirection: 'asc' }),
    )
    vi.useFakeTimers()
    await wrapper.get('#checks-search').setValue('customer')
    await vi.advanceTimersByTimeAsync(250)
    await flushPromises()
    expect(api.getQualityChecks).toHaveBeenLastCalledWith(
      expect.objectContaining({ search: 'customer', offset: 0 }),
    )
    expect(window.location.hash).toContain('q=customer')
  })

  it('restores a direct bookmark and does not invent a domain or measurement', async () => {
    window.history.replaceState(
      null,
      '',
      '#data-quality/checks?domain=7&outcome=error&severity=high&offset=25',
    )
    vi.mocked(api.getQualityChecks).mockResolvedValue(
      inventory({
        total: 60,
        items: [
          {
            ...check,
            asset: { ...check.asset!, data_domain_id: null, data_domain_name: null },
            latest_result: null,
            current_outcome: 'not_evaluated',
          },
        ],
      }),
    )
    const wrapper = open()
    await flushPromises()
    expect(api.getQualityChecks).toHaveBeenCalledExactlyOnceWith(
      expect.objectContaining({ dataDomainId: 7, outcome: 'error', severity: 'high', offset: 25 }),
    )
    expect(wrapper.get('tbody').text()).toContain('Not evaluated')
    expect(wrapper.get('tbody').text()).toContain('—')
    expect(wrapper.get('tbody').text()).not.toContain('Customer ID completenessCustomer')
    expect(wrapper.find('a[href="#domains/7"]').exists()).toBe(false)
  })

  it('keeps the table usable on trend failure and retries independently', async () => {
    vi.mocked(api.getCheckTrends).mockRejectedValueOnce(new Error('Unavailable'))
    const wrapper = open()
    await flushPromises()
    expect(wrapper.get('table').text()).toContain(check.name)
    expect(wrapper.get('[role="alert"]').text()).toContain('Measurement trends are unavailable')
    await wrapper.get('[role="alert"] button').trigger('click')
    await flushPromises()
    expect(wrapper.find('[role="alert"]').exists()).toBe(false)
    expect(api.getQualityChecks).toHaveBeenCalledTimes(1)
  })

  it('supports empty, loading and retry states without zero-shaped fallbacks', async () => {
    vi.mocked(api.getQualityChecks).mockRejectedValueOnce(new Error('Unavailable'))
    const wrapper = open()
    expect(wrapper.get('[role="status"]').text()).toContain('Loading quality checks')
    await flushPromises()
    expect(wrapper.find('table').exists()).toBe(false)
    expect(wrapper.get('[role="alert"]').text()).toContain('could not be loaded')
    vi.mocked(api.getQualityChecks).mockResolvedValue(inventory({ total: 0, items: [] }))
    await wrapper.get('[role="alert"] button').trigger('click')
    await flushPromises()
    expect(wrapper.text()).toContain('No active quality checks yet')
    expect(api.getCheckTrends).not.toHaveBeenCalled()
  })

  it('opens complete read-only history with trend periods, server date filters and full Asset navigation', async () => {
    const wrapper = open()
    await flushPromises()
    await wrapper.get('.quality-checks__history').trigger('click')
    await flushPromises()
    const dialog = wrapper.findComponent(AssetQualityCheckDialog)
    expect(dialog.get('h2').text()).toBe(check.name)
    expect(dialog.get('.quality-check-dialog__metadata').text()).toContain('External check ID')
    expect(dialog.get('[data-section="current-result"]').text()).toContain('Fail')
    expect(dialog.get('.quality-check-dialog__asset-context a').text()).toBe('Customer master')
    expect(dialog.get('.quality-check-dialog__footer').text()).toContain('Close')
    expect(dialog.get('.quality-check-dialog__footer').text()).not.toContain('View asset')
    expect(dialog.get('.quality-check-dialog__overview-grid').element.children).toHaveLength(5)
    expect(dialog.get('.quality-check-dialog__overview-grid').text()).toContain('Measurement trend')
    expect(dialog.get('.quality-check-dialog__overview-grid').text()).toContain('Recent results')
    expect(dialog.text()).toContain('missing_count(customer_id)')
    expect(dialog.text()).toContain('Run 0')
    expect(dialog.text()).toContain('Execution reference')
    await dialog.get('.quality-check-dialog__nav button:nth-child(2)').trigger('click')
    expect(
      dialog.get('.quality-check-dialog__nav button:nth-child(2)').attributes('aria-current'),
    ).toBe('location')
    await dialog.get('.quality-check-dialog__row-details summary').trigger('click')
    expect(dialog.text()).toContain('Record status:')
    await chooseSelectOption(dialog, 'quality-check-chart-period', 'Last 7 days')
    await flushPromises()
    expect(api.getCheckTrends).toHaveBeenLastCalledWith([1], 7)
    await chooseSelectOption(dialog, 'quality-check-result-period', 'Last 90 days')
    await flushPromises()
    expect(api.getCheckHistoryInPeriod).toHaveBeenLastCalledWith(
      1,
      0,
      expect.any(String),
      expect.any(String),
    )
    await dialog.get('[aria-label="Close Customer ID completeness"]').trigger('click')
    await flushPromises()
    expect(wrapper.find('dialog').exists()).toBe(false)
  })

  it('does not replace a newer result page with a stale in-flight response', async () => {
    let finish!: (value: DataQualityCheckPage) => void
    vi.mocked(api.getQualityChecks).mockReturnValueOnce(
      new Promise((resolve) => {
        finish = resolve
      }),
    )
    const wrapper = open()
    await wrapper.get('#checks-outcome').setValue('warn')
    await flushPromises()
    finish(inventory({ items: [{ ...check, name: 'Wrong stale check' }] }))
    await flushPromises()
    expect(wrapper.get('tbody').text()).not.toContain('Wrong stale check')
  })
})

describe('Measurement trend semantics', () => {
  it('uses actual times and values, remains neutral, and never interpolates a missing result', () => {
    const wrapper = mount(CheckMeasurementTrend, {
      props: {
        points: [
          results[0],
          { ...results[1], measured_value: null, measured_value_json: null },
          results[2],
        ],
      },
    })
    expect(wrapper.findAll('circle')).toHaveLength(2)
    expect(wrapper.get('path').attributes('d')).not.toContain('L')
    expect(wrapper.get('svg').attributes('aria-label')).toContain(
      'direction does not imply quality improvement',
    )
  })
  it('shows structured outcome history or insufficient history instead of a numeric chart', () => {
    const wrapper = mount(CheckMeasurementTrend, {
      props: {
        points: results.map((row) => ({
          ...row,
          measured_value: null,
          measured_value_json: { segments: ['A'] },
        })),
      },
    })
    expect(wrapper.find('svg').exists()).toBe(false)
    expect(wrapper.get('[aria-label="Historical outcome timeline"]').text()).toContain('Fail')
    const empty = mount(CheckMeasurementTrend, { props: { points: [] } })
    expect(empty.text()).toContain('Insufficient history')
  })
  it('never draws incompatible units on a shared numeric scale and only shows actual compatible thresholds', () => {
    const wrapper = mount(CheckMeasurementTrend, {
      props: {
        points: results.map((row) => ({
          ...row,
          threshold_json: { minimum: 95, unit: 'percent' },
        })),
        expanded: true,
      },
    })
    expect(wrapper.findAll('.check-trend__thresholds line')).toHaveLength(1)
    expect(wrapper.findAll('circle')).toHaveLength(3)
    const mixed = mount(CheckMeasurementTrend, {
      props: { points: [results[0], { ...results[1], measured_value_json: { unit: 'rows' } }] },
    })
    expect(mixed.find('svg').exists()).toBe(false)
    expect(mixed.text()).toContain('Measurement units changed')
    const explicitUnits = mount(CheckMeasurementTrend, {
      props: {
        points: [
          { ...results[0], measured_unit: 'percent' },
          { ...results[1], measured_unit: 'rows' },
        ],
      },
    })
    expect(explicitUnits.find('svg').exists()).toBe(false)
    expect(explicitUnits.text()).toContain('Measurement units changed')
  })
})

it('provides persistent, directly addressable Assets and Checks navigation', () => {
  sessionStorage.setItem('marketplace.view-return:anonymous:data-quality', 'quality=red')
  const wrapper = mount(DataQualityViewNavigation, { props: { checks: true } })
  expect(wrapper.get('a[aria-current="page"]').attributes('href')).toBe('#data-quality/checks')
  expect(wrapper.get('a:first-child').attributes('href')).toBe('#data-quality?quality=red')
})

it('keeps mobile Check search visible and preserves filters when disclosure closes', async () => {
  vi.stubGlobal('matchMedia', () => ({
    matches: true,
    addEventListener: vi.fn(),
    removeEventListener: vi.fn(),
  }))
  const wrapper = mount(DataQualityChecksInventory, {
    props: { domainId: 17 },
    attachTo: document.body,
  })
  wrappers.push(wrapper)
  await flushPromises()
  const trigger = wrapper.get('.marketplace-filter-panel__trigger')
  expect(wrapper.get('#checks-search').isVisible()).toBe(true)
  expect(wrapper.get('#checks-severity').isVisible()).toBe(false)
  await trigger.trigger('click')
  await wrapper.get('#checks-severity').setValue('critical')
  await flushPromises()
  expect(trigger.text()).toContain('(1)')
  const severity = wrapper.get<HTMLSelectElement>('#checks-severity')
  severity.element.focus()
  await severity.trigger('keydown', { key: 'Escape' })
  expect(trigger.attributes('aria-expanded')).toBe('false')
  expect(document.activeElement).toBe(trigger.element)
  expect(wrapper.get('#checks-search').isVisible()).toBe(true)
  await trigger.trigger('click')
  expect(severity.element.value).toBe('critical')
  expect(api.getQualityChecks).toHaveBeenLastCalledWith(
    expect.objectContaining({ dataDomainId: 17, severity: 'critical' }),
  )
})

it('keeps embedded Checks scoped to their Domain when filters clear', async () => {
  const wrapper = mount(DataQualityChecksInventory, { props: { domainId: 17 } })
  wrappers.push(wrapper)
  await flushPromises()
  expect(api.getQualityChecks).toHaveBeenLastCalledWith(
    expect.objectContaining({ dataDomainId: 17 }),
  )
  expect(wrapper.find('#checks-domain-trigger').exists()).toBe(false)
  await wrapper.get('#checks-severity').setValue('critical')
  await flushPromises()
  await wrapper
    .findAll('button')
    .find((button) => button.text() === 'Clear all')!
    .trigger('click')
  await flushPromises()
  expect(api.getQualityChecks).toHaveBeenLastCalledWith(
    expect.objectContaining({ dataDomainId: 17, severity: undefined }),
  )
})
