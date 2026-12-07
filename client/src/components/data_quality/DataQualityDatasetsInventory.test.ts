import { flushPromises, mount } from '@vue/test-utils'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import * as api from '../../services/dataQuality'
import type { DataQualityDatasetPage, DataQualityDatasetRead } from '../../services/dataQuality'
import { chooseSelectOption } from '../../testUtils'
import DataQualityDatasetsInventory from './DataQualityDatasetsInventory.vue'

vi.mock('../../services/dataQuality', async (original) => ({
  ...(await original<typeof import('../../services/dataQuality')>()),
  getQualityDatasets: vi.fn(),
  getQualityDatasetOwners: vi.fn(),
  getAssetQualityChecks: vi.fn(),
}))
vi.mock('../../composables/useDataQualityFilterOptions', async () => {
  const { ref } = await import('vue')
  return {
    useDataQualityFilterOptions: () => ({
      domains: ref([{ id: 7, name: 'Customer' }]),
      sourceSystems: ref([{ id: 12, name: 'Unity Catalog' }]),
      optionsError: ref(''),
      loadOptions: vi.fn(),
    }),
  }
})
const dataset: DataQualityDatasetRead = {
  id: 45,
  name: 'customers',
  qualified_name: 'unity_catalog://warehouse/customer/public/customers',
  source_system_id: 12,
  source_system_name: 'Unity Catalog',
  data_domain_id: 7,
  data_domain_name: 'Customer',
  owner_id: 4,
  owner_name: 'Diego Lopes',
  total_checks: 18,
  passed_checks: 13,
  warned_checks: 0,
  failed_checks: 5,
  error_checks: 0,
  missing_checks: 0,
  quality_status: 'critical',
  last_scan_at: '2026-11-21T14:57:00Z',
  last_scan_status: 'completed',
}
const result = (changes: Partial<DataQualityDatasetPage> = {}): DataQualityDatasetPage => ({
  items: [dataset],
  total: 13,
  offset: 0,
  limit: 25,
  summary: {
    datasets_with_checks: 13,
    healthy: 6,
    needs_attention: 2,
    critical: 5,
    not_assessed: 0,
  },
  ...changes,
})
const wrappers: ReturnType<typeof mount>[] = []
function open() {
  const wrapper = mount(DataQualityDatasetsInventory, { attachTo: document.body })
  wrappers.push(wrapper)
  return wrapper
}
beforeEach(() => {
  history.replaceState(null, '', '#data-quality/datasets')
  sessionStorage.clear()
  vi.mocked(api.getQualityDatasets).mockReset().mockResolvedValue(result())
  vi.mocked(api.getQualityDatasetOwners)
    .mockReset()
    .mockResolvedValue({
      items: [{ id: 4, name: 'Diego Lopes' }],
      total: 1,
      offset: 0,
      limit: 25,
    })
})
afterEach(() => {
  wrappers.forEach((wrapper) => wrapper.unmount())
  wrappers.length = 0
  vi.useRealTimers()
})
describe('Table-level quality datasets inventory', () => {
  it('presents server summary, canonical table links, nonzero outcome pills and working actions without invented columns', async () => {
    const wrapper = open()
    await flushPromises()
    expect(api.getQualityDatasets).toHaveBeenCalledExactlyOnceWith(
      expect.objectContaining({
        sortBy: 'last_scan_at',
        sortDirection: 'desc',
        offset: 0,
        limit: 25,
      }),
    )
    expect(wrapper.findAll('.data-quality__metric strong').map((item) => item.text())).toEqual([
      '13',
      '6',
      '2',
      '5',
      '0',
    ])
    expect(wrapper.get('a[href="#assets/45?tab=data-quality"]').text()).toContain('customers')
    expect(wrapper.get('[aria-label="13 passed checks for customers"]').text()).toBe('13')
    expect(wrapper.get('[aria-label="5 failed checks for customers"]').text()).toBe('5')
    expect(wrapper.find('[aria-label="0 warning checks for customers"]').exists()).toBe(false)
    expect(api.getAssetQualityChecks).not.toHaveBeenCalled()
    expect(wrapper.get('time').text()).toContain('UTC')
    expect(wrapper.get('tbody').text()).toContain('Diego Lopes')
    expect(wrapper.find('input[type="checkbox"]').exists()).toBe(false)
    expect(wrapper.findAll('th').map((cell) => cell.text())).not.toContain('Version')
    expect(wrapper.findAll('th').map((cell) => cell.text())).not.toContain('Anomalies')
    await wrapper.get('button[aria-label="Actions for customers"]').trigger('click')
    await flushPromises()
    expect(wrapper.get('[role="menuitem"][href="#assets/45?tab=data-quality"]').text()).toBe(
      'View quality details',
    )
  })

  it('combines all sidebar filters on the server and clears them to the first page', async () => {
    window.history.replaceState(
      null,
      '',
      '#data-quality/datasets?q=Customer&sort=last_scan_at&direction=desc',
    )
    const wrapper = open()
    await flushPromises()
    for (const [id, label] of [
      ['datasets-quality', 'Critical'],
      ['datasets-domain', 'Customer'],
      ['datasets-source', 'Unity Catalog'],
      ['datasets-owner', 'Diego Lopes'],
    ])
      await chooseSelectOption(wrapper, id, label)
    expect(api.getQualityDatasets).toHaveBeenLastCalledWith(
      expect.objectContaining({
        qualityStatus: 'critical',
        dataDomainId: 7,
        sourceSystemId: 12,
        ownerId: 4,
        offset: 0,
      }),
    )
    expect(location.hash).toContain('owner=4')
    await wrapper.get('.marketplace-filter-panel__heading button').trigger('click')
    await flushPromises()
    expect(api.getQualityDatasets).toHaveBeenLastCalledWith(
      expect.objectContaining({
        search: 'Customer',
        sortBy: 'last_scan_at',
        sortDirection: 'desc',
        qualityStatus: undefined,
        dataDomainId: undefined,
        sourceSystemId: undefined,
        ownerId: undefined,
        offset: 0,
      }),
    )
  })

  it('debounces search and does not strand an in-flight load when only whitespace changes', async () => {
    vi.useFakeTimers()
    let complete!: (value: DataQualityDatasetPage) => void
    vi.mocked(api.getQualityDatasets).mockImplementationOnce(
      () =>
        new Promise((resolve) => {
          complete = resolve
        }),
    )
    const wrapper = open()
    await wrapper.get('#datasets-search').setValue(' ')
    complete(result())
    await flushPromises()
    await vi.advanceTimersByTimeAsync(250)
    await flushPromises()
    expect(wrapper.find('[aria-label="Loading datasets with quality checks"]').exists()).toBe(false)
    vi.mocked(api.getQualityDatasets).mockClear()
    await wrapper.get('#datasets-search').setValue('cus')
    await vi.advanceTimersByTimeAsync(200)
    await wrapper.get('#datasets-search').setValue('customers')
    await vi.advanceTimersByTimeAsync(249)
    expect(api.getQualityDatasets).not.toHaveBeenCalled()
    await vi.advanceTimersByTimeAsync(1)
    await flushPromises()
    expect(api.getQualityDatasets).toHaveBeenCalledExactlyOnceWith(
      expect.objectContaining({ search: 'customers', offset: 0 }),
    )
  })

  it('restores URL filters and page size, then resets table-level pagination on sorting or row-count changes', async () => {
    history.replaceState(
      null,
      '',
      '#data-quality/datasets?q=customers&domain=7&owner=4&limit=10&offset=10',
    )
    const wrapper = open()
    await flushPromises()
    expect(wrapper.get('#datasets-search').element).toHaveProperty('value', 'customers')
    expect(api.getQualityDatasets).toHaveBeenLastCalledWith(
      expect.objectContaining({
        search: 'customers',
        dataDomainId: 7,
        ownerId: 4,
        offset: 10,
        limit: 10,
      }),
    )
    expect(api.getQualityDatasetOwners).toHaveBeenCalledWith('', 4)
    await wrapper.get('th[aria-sort="descending"] button').trigger('click')
    await flushPromises()
    expect(api.getQualityDatasets).toHaveBeenLastCalledWith(
      expect.objectContaining({ sortBy: 'last_scan_at', sortDirection: 'asc', offset: 0 }),
    )
    await wrapper.get('[aria-label="Next datasets page"]').trigger('click')
    await flushPromises()
    expect(api.getQualityDatasets).toHaveBeenLastCalledWith(expect.objectContaining({ offset: 10 }))
    await chooseSelectOption(wrapper, 'datasets-page-size', '50')
    await flushPromises()
    expect(api.getQualityDatasets).toHaveBeenLastCalledWith(
      expect.objectContaining({ limit: 50, offset: 0 }),
    )
  })

  it('distinguishes loading, initial empty and filtered empty without claiming health', async () => {
    vi.mocked(api.getQualityDatasets).mockResolvedValue(
      result({
        items: [],
        total: 0,
        summary: {
          datasets_with_checks: 0,
          healthy: 0,
          needs_attention: 0,
          critical: 0,
          not_assessed: 0,
        },
      }),
    )
    const wrapper = open()
    expect(wrapper.text()).toContain('Loading datasets with quality checks')
    await flushPromises()
    expect(wrapper.text()).toContain('No datasets with configured checks were found.')
    expect(wrapper.findAll('.data-quality__metric strong').map((item) => item.text())).toEqual([
      '0',
      '0',
      '0',
      '0',
      '0',
    ])
    await chooseSelectOption(wrapper, 'datasets-quality', 'Critical')
    expect(wrapper.text()).toContain('No datasets match the current filters')
    expect(wrapper.findAll('button').some((button) => button.text() === 'Clear all')).toBe(true)
  })

  it('surfaces failures separately from empty results and retries the same request', async () => {
    vi.mocked(api.getQualityDatasets).mockRejectedValueOnce(new Error('unavailable'))
    const wrapper = open()
    await flushPromises()
    expect(wrapper.get('[role="alert"]').text()).toContain('could not be loaded')
    expect(wrapper.text()).not.toContain('No datasets')
    expect(wrapper.findAll('.data-quality__metric strong').map((item) => item.text())).toEqual([
      '—',
      '—',
      '—',
      '—',
      '—',
    ])
    await wrapper.get('[role="alert"] button').trigger('click')
    await flushPromises()
    expect(wrapper.find('[role="alert"]').exists()).toBe(false)
    expect(wrapper.get('tbody').text()).toContain('customers')
  })

  it('shows unavailable ownership and scan values and preserves failed collection state alongside actual evidence', async () => {
    vi.mocked(api.getQualityDatasets).mockResolvedValue(
      result({
        items: [
          {
            ...dataset,
            owner_id: null,
            owner_name: null,
            qualified_name: null,
            last_scan_at: null,
            last_scan_status: null,
          },
          {
            ...dataset,
            id: 46,
            name: 'orders',
            last_scan_status: 'failed',
            quality_status: 'not_assessed',
            failed_checks: 0,
            passed_checks: 18,
          },
        ],
      }),
    )
    const wrapper = open()
    await flushPromises()
    expect(wrapper.get('tbody').text()).toContain('Not assigned')
    expect(wrapper.get('tbody').text()).toContain('Not available')
    expect(wrapper.get('tbody tr:last-child').text()).toContain('Failed')
    expect(wrapper.get('tbody tr:last-child time').attributes('title')).toContain(
      dataset.last_scan_at,
    )
  })
})
