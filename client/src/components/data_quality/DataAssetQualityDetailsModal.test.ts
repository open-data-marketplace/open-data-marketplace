import { flushPromises, mount } from '@vue/test-utils'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import * as api from '../../services/dataQuality'
import type { DataProductAsset } from '../../services/dataProductAssets'
import DataAssetQualityDetailsModal from './DataAssetQualityDetailsModal.vue'
import { scoreDetails, scoreItem } from './scorePopoverFixtures'

vi.mock('../../services/dataQuality', async (original) => ({
  ...(await original<typeof import('../../services/dataQuality')>()),
  getDataQualityScoreDetails: vi.fn(),
}))
const link = (id = 5): DataProductAsset => ({
  id,
  asset: {
    ...scoreItem(id).asset_record,
    external_qualified_name: 'CRM / customer / dim_customer',
  },
  asset_type_name: 'Table',
  source_system_name: 'CRM',
})
const wrappers: ReturnType<typeof mount>[] = []
function open(id = 5) {
  const wrapper = mount(DataAssetQualityDetailsModal, {
    props: { asset: link(id) },
    attachTo: document.body,
  })
  wrappers.push(wrapper)
  return wrapper
}
beforeEach(() => {
  vi.mocked(api.getDataQualityScoreDetails).mockReset().mockResolvedValue(scoreDetails())
})
afterEach(() => {
  wrappers.forEach((wrapper) => wrapper.unmount())
  wrappers.length = 0
})

describe('Asset-specific quality details', () => {
  it('uses the selected Asset identity and backend direct summary, never Product totals', async () => {
    const wrapper = open()
    await flushPromises()
    expect(api.getDataQualityScoreDetails).toHaveBeenCalledExactlyOnceWith(5, 0)
    expect(wrapper.get('h2').text()).toBe('Asset 5')
    expect(wrapper.text()).toContain('Table · CRM / customer / dim_customer')
    expect(wrapper.get('.asset-quality-modal__score').text()).toContain('66.67%')
    expect(wrapper.get('.asset-quality-modal__score').text()).toContain('Critical')
    expect(wrapper.findAll('tbody tr')).toHaveLength(3)
    const row = wrapper.get('tbody tr')
    expect(row.text()).toContain('Completeness')
    expect(row.text()).toContain('Medium')
    expect(row.text()).toContain('Fail')
    expect(row.text()).toContain('91.2%')
    expect(row.text()).toContain('Minimum 95')
    expect(row.text()).toContain('2026')
    expect(wrapper.get('a').attributes('href')).toBe('#assets/5?tab=data-quality')
    await wrapper.get('a').trigger('click')
    expect(wrapper.emitted('close')).toHaveLength(1)
  })

  it('pages only selected-Asset checks without a history request', async () => {
    vi.mocked(api.getDataQualityScoreDetails)
      .mockResolvedValueOnce(scoreDetails({ total_checks: 7 }))
      .mockResolvedValueOnce(
        scoreDetails({ total_checks: 7, offset: 5, checks: [scoreDetails().checks[2]] }),
      )
    const wrapper = open()
    await flushPromises()
    await wrapper.get('.asset-quality-modal__pagination button:last-child').trigger('click')
    await flushPromises()
    expect(api.getDataQualityScoreDetails).toHaveBeenLastCalledWith(5, 5)
    expect(wrapper.get('.asset-quality-modal__pagination').text()).toContain('6–7 of 7')
    expect(wrapper.findAll('tbody tr')).toHaveLength(1)
  })

  it('keeps a null score neutral and distinguishes absent configuration from missing evidence', async () => {
    vi.mocked(api.getDataQualityScoreDetails).mockResolvedValue(
      scoreDetails({
        score: null,
        rag_status: 'unknown',
        coverage: '0',
        total_checks: 0,
        passed_checks: 0,
        failed_checks: 0,
        checks: [],
        latest_execution_at: null,
      }),
    )
    const wrapper = open()
    await flushPromises()
    expect(wrapper.get('.asset-quality-modal__score').text()).toContain('Not assessed')
    expect(wrapper.find('[role="progressbar"]').exists()).toBe(false)
    expect(wrapper.text()).toContain('No Data Quality Checks configured.')
    expect(wrapper.text()).toContain('Never')
    expect(wrapper.find('table').exists()).toBe(false)
    expect(wrapper.find('a').exists()).toBe(true)
  })

  it('shows technical errors and missing coverage separately from failed checks', async () => {
    vi.mocked(api.getDataQualityScoreDetails).mockResolvedValue(
      scoreDetails({
        rag_status: 'unknown',
        coverage: '40',
        error_checks: 1,
        missing_checks: 2,
        failed_checks: 0,
        checks: [{ ...scoreDetails().checks[0], outcome: 'not_evaluated' }],
      }),
    )
    const wrapper = open()
    await flushPromises()
    expect(wrapper.text()).toContain('1 technical execution errors · 2 missing or stale results')
    expect(wrapper.text()).toContain('insufficient coverage')
    expect(wrapper.get('tbody').text()).toContain('Not evaluated')
    expect(wrapper.get('tbody').text()).not.toContain('Fail')
  })

  it('never derives measurement units from check names and exposes structured evidence', async () => {
    const check = scoreDetails().checks[0]
    const result = check.result!
    vi.mocked(api.getDataQualityScoreDetails).mockResolvedValue(
      scoreDetails({
        checks: [
          {
            ...check,
            name: 'Completeness percent',
            result: {
              ...result,
              measured_value: '1084232',
              measured_value_json: null,
              threshold_json: { minimum: 1000000 },
            },
          },
          {
            ...check,
            id: 2,
            name: 'Structured statistics',
            outcome: 'error',
            result: {
              ...result,
              measured_value: null,
              measured_value_json: { segments: ['A', 'B'] },
              threshold_json: { allowed: ['A'] },
            },
          },
        ],
      }),
    )
    const wrapper = open()
    await flushPromises()
    expect(wrapper.findAll('tbody tr')[0].text()).toContain('1,084,232')
    expect(wrapper.findAll('tbody tr')[0].text()).not.toContain('1,084,232%')
    expect(wrapper.findAll('tbody tr')[1].text()).toContain('Structured value')
    expect(wrapper.findAll('tbody tr')[1].text()).toContain('Threshold:')
    expect(wrapper.findAll('tbody tr')[1].text()).toContain('Error')
  })

  it('offers explicit retry and remains closeable while loading and after failure', async () => {
    vi.mocked(api.getDataQualityScoreDetails).mockRejectedValueOnce(new Error('Unavailable'))
    const wrapper = open()
    expect(wrapper.get('[aria-label="Close Asset 5"]').attributes('disabled')).toBeUndefined()
    await flushPromises()
    expect(wrapper.get('[role="alert"]').text()).toContain('could not be loaded')
    await wrapper.get('[role="alert"] button').trigger('click')
    await flushPromises()
    expect(wrapper.find('table').exists()).toBe(true)
    await wrapper.get('[aria-label="Close Asset 5"]').trigger('click')
    await flushPromises()
    expect(wrapper.emitted('close')).toHaveLength(1)
  })

  it('invalidates an in-flight response when the selected Asset changes', async () => {
    let resolveFirst!: (value: api.DataQualityScoreDetails) => void
    vi.mocked(api.getDataQualityScoreDetails).mockReturnValueOnce(
      new Promise((resolve) => {
        resolveFirst = resolve
      }),
    )
    const wrapper = open()
    await wrapper.setProps({ asset: link(9) })
    await flushPromises()
    resolveFirst(scoreDetails({ score: '12', checks: [] }))
    await flushPromises()
    expect(api.getDataQualityScoreDetails).toHaveBeenLastCalledWith(9, 0)
    expect(wrapper.get('h2').text()).toBe('Asset 9')
    expect(wrapper.get('.asset-quality-modal__score').text()).toContain('66.67%')
    expect(wrapper.get('.asset-quality-modal__score').text()).not.toContain('12%')
  })
})
