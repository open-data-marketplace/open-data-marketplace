import { flushPromises, mount, type VueWrapper } from '@vue/test-utils'
import { defineComponent, ref } from 'vue'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import * as api from '../../services/dataQuality'
import DatasetChecksPopover from './DatasetChecksPopover.vue'

vi.mock('../../services/dataQuality', async (original) => ({
  ...(await original<typeof import('../../services/dataQuality')>()),
  getAssetQualityChecks: vi.fn(),
}))
const dataset: api.DataQualityDatasetRead = {
  id: 45,
  name: 'customers',
  qualified_name: 'catalog.public.customers',
  source_system_id: 12,
  source_system_name: 'Unity Catalog',
  data_domain_id: 7,
  data_domain_name: 'Customer',
  owner_id: null,
  owner_name: null,
  total_checks: 8,
  passed_checks: 2,
  warned_checks: 2,
  failed_checks: 2,
  error_checks: 1,
  missing_checks: 1,
  quality_status: 'critical',
  last_scan_at: '2026-11-21T14:57:00Z',
  last_scan_status: 'completed',
}
function check(
  id = 1,
  outcome: api.DataQualityCheckRead['current_outcome'] = 'pass',
): api.DataQualityCheckRead {
  return {
    id,
    asset_id: 46,
    name: `Customer identifier ${id}`,
    description: null,
    check_type: 'completeness',
    provider: 'soda',
    external_instance: null,
    external_check_id: null,
    external_url: null,
    definition: null,
    severity: 'critical',
    weight: '1.00',
    status: 'active',
    freshness_interval_hours: 24,
    created_at: '2026-11-21T14:57:00Z',
    updated_at: '2026-11-21T14:57:00Z',
    latest_result: null,
    current_outcome: outcome,
    asset: {
      id: 46,
      name: 'customer_id',
      asset_type_id: 4,
      asset_type_name: 'Column',
      asset_type_code: 'column',
      source_system_id: 12,
    },
  }
}
function page(items = [check()]): api.DataQualityCheckPage {
  return { items, total: items.length, limit: 10, offset: 0 }
}
const wrappers: VueWrapper[] = []
function open() {
  const row = ref(dataset)
  const selected = vi.fn()
  const host = defineComponent({
    components: { DatasetChecksPopover },
    setup: () => ({ row, opened: ref(false), selected }),
    template: '<DatasetChecksPopover :item="row" v-model:open="opened" @select="selected" />',
  })
  const wrapper = mount(host, { attachTo: document.body })
  wrappers.push(wrapper)
  return { wrapper, row, selected }
}
const panel = () => document.querySelector<HTMLElement>('.dataset-check-popover')
beforeEach(() => {
  vi.mocked(api.getAssetQualityChecks).mockReset().mockResolvedValue(page())
})
afterEach(() => {
  wrappers.splice(0).forEach((wrapper) => wrapper.unmount())
  vi.useRealTimers()
  vi.restoreAllMocks()
  document.body.innerHTML = ''
})
describe('Dataset status Check popover', () => {
  it('loads only after hover intent, bridges the pointer gap, then closes and reuses a short-lived cache', async () => {
    vi.useFakeTimers()
    const { wrapper } = open()
    const badge = wrapper.get('[data-check-status="pass"]')
    expect(api.getAssetQualityChecks).not.toHaveBeenCalled()
    await badge.trigger('pointerenter', { pointerType: 'mouse' })
    await vi.advanceTimersByTimeAsync(179)
    expect(panel()).toBeNull()
    await vi.advanceTimersByTimeAsync(1)
    await flushPromises()
    expect(api.getAssetQualityChecks).toHaveBeenCalledExactlyOnceWith(45, {
      offset: 0,
      includeDescendants: true,
      outcome: 'pass',
    })
    await badge.trigger('pointerleave')
    await vi.advanceTimersByTimeAsync(150)
    panel()!.dispatchEvent(new Event('pointerenter'))
    await vi.advanceTimersByTimeAsync(500)
    expect(panel()).not.toBeNull()
    panel()!.dispatchEvent(new Event('pointerleave'))
    await vi.advanceTimersByTimeAsync(200)
    expect(panel()).toBeNull()
    await badge.trigger('pointerenter', { pointerType: 'mouse' })
    await vi.advanceTimersByTimeAsync(180)
    await flushPromises()
    expect(api.getAssetQualityChecks).toHaveBeenCalledTimes(1)
    document.dispatchEvent(new Event('pointerdown', { bubbles: true }))
    await flushPromises()
    await vi.advanceTimersByTimeAsync(30_000)
    await badge.trigger('pointerenter', { pointerType: 'mouse' })
    await vi.advanceTimersByTimeAsync(180)
    await flushPromises()
    expect(api.getAssetQualityChecks).toHaveBeenCalledTimes(2)
  })

  it('opens on focus, tabs into an actual Column Check, and restores focus on Escape without reopening', async () => {
    const { wrapper } = open()
    const badge = wrapper.get('[data-check-status="pass"]')
    ;(badge.element as HTMLButtonElement).focus()
    await flushPromises()
    expect(badge.attributes('aria-expanded')).toBe('true')
    expect(panel()!.textContent).toContain('customer_id · Completeness')
    await badge.trigger('keydown', { key: 'Tab' })
    expect(document.activeElement?.classList.contains('dataset-check-popover__row')).toBe(true)
    document.dispatchEvent(new KeyboardEvent('keydown', { key: 'Escape', bubbles: true }))
    await flushPromises()
    expect(document.activeElement).toBe(badge.element)
    expect(panel()).toBeNull()
    expect(badge.attributes('aria-expanded')).toBe('false')
  })

  it('pins click/touch activation, closes on click-away, and emits the real Check for the existing detail dialog', async () => {
    vi.useFakeTimers()
    const { wrapper, selected } = open()
    const badge = wrapper.get('[data-check-status="pass"]')
    await badge.trigger('pointerenter', { pointerType: 'touch' })
    await vi.advanceTimersByTimeAsync(500)
    expect(api.getAssetQualityChecks).not.toHaveBeenCalled()
    await badge.trigger('click')
    await flushPromises()
    await badge.trigger('pointerleave')
    await vi.advanceTimersByTimeAsync(500)
    expect(panel()).not.toBeNull()
    expect(panel()!.querySelector('footer a')?.getAttribute('href')).toBe(
      '#assets/45?tab=data-quality',
    )
    panel()!.querySelector<HTMLButtonElement>('.dataset-check-popover__row')!.click()
    await flushPromises()
    expect(selected).toHaveBeenCalledExactlyOnceWith(check())
    expect(panel()).toBeNull()
    ;(badge.element as HTMLButtonElement).blur()
    ;(badge.element as HTMLButtonElement).focus()
    await flushPromises()
    expect(panel()).toBeNull()
    await badge.trigger('click')
    await flushPromises()
    document.body.dispatchEvent(new Event('pointerdown', { bubbles: true }))
    await flushPromises()
    expect(panel()).toBeNull()
  })

  it('combines bounded error and missing reads, deduplicates, and never presents historical Pass as current health', async () => {
    const { wrapper, row } = open()
    row.value = { ...dataset, error_checks: 7, missing_checks: 7, total_checks: 20 }
    await flushPromises()
    vi.mocked(api.getAssetQualityChecks).mockImplementation(async (_id, options) =>
      page(
        Array.from({ length: 8 }, (_, index) =>
          check(
            index + (options.outcome === 'error' ? 1 : 7),
            options.outcome === 'error' ? 'error' : 'not_evaluated',
          ),
        ),
      ),
    )
    await wrapper.get('[data-check-status="not_assessed"]').trigger('click')
    await flushPromises()
    expect(api.getAssetQualityChecks).toHaveBeenCalledTimes(2)
    expect(api.getAssetQualityChecks).toHaveBeenCalledWith(45, {
      offset: 0,
      includeDescendants: true,
      outcome: 'error',
    })
    expect(api.getAssetQualityChecks).toHaveBeenCalledWith(45, {
      offset: 0,
      includeDescendants: true,
      outcome: 'not_evaluated',
    })
    expect(panel()!.querySelectorAll('.dataset-check-popover__row')).toHaveLength(10)
    expect(
      new Set(
        [...panel()!.querySelectorAll('.dataset-check-popover__row strong')].map(
          (element) => element.textContent,
        ),
      ).size,
    ).toBe(10)
    expect(panel()!.textContent).toContain('Not assessed checks')
    expect(panel()!.textContent).toContain('View all 20 checks')
  })

  it('isolates late responses when status changes and invalidates cached rows after the inventory refreshes', async () => {
    let resolve!: (value: api.DataQualityCheckPage) => void
    vi.mocked(api.getAssetQualityChecks)
      .mockImplementationOnce(
        () =>
          new Promise((done) => {
            resolve = done
          }),
      )
      .mockResolvedValue(page([check(2, 'warn')]))
    const { wrapper, row } = open()
    await wrapper.get('[data-check-status="pass"]').trigger('focus')
    await flushPromises()
    await wrapper.get('[data-check-status="warn"]').trigger('focus')
    await flushPromises()
    resolve(page([check()]))
    await flushPromises()
    expect(panel()!.textContent).toContain('Customer identifier 2')
    expect(panel()!.textContent).not.toContain('Customer identifier 1')
    row.value = { ...dataset, warned_checks: 3 }
    await flushPromises()
    expect(panel()).toBeNull()
    await wrapper.get('[data-check-status="warn"]').trigger('click')
    await flushPromises()
    expect(api.getAssetQualityChecks).toHaveBeenCalledTimes(3)
  })

  it('pins a newly selected status rather than closing the previous pinned preview', async () => {
    vi.mocked(api.getAssetQualityChecks).mockImplementation(async (_id, options) =>
      page([check(1, options.outcome || 'pass')]),
    )
    const { wrapper } = open()
    await wrapper.get('[data-check-status="pass"]').trigger('click')
    await flushPromises()
    const warning = wrapper.get('[data-check-status="warn"]')
    ;(warning.element as HTMLButtonElement).focus()
    await flushPromises()
    await warning.trigger('click')
    await flushPromises()
    expect(panel()).not.toBeNull()
    expect(panel()!.getAttribute('aria-label')).toBe('Warning checks for customers')
    expect(api.getAssetQualityChecks).toHaveBeenCalledTimes(2)
  })

  it('keeps a cached status isolated from a late request for another status', async () => {
    vi.mocked(api.getAssetQualityChecks).mockResolvedValueOnce(page([check(2, 'warn')]))
    const { wrapper } = open()
    await wrapper.get('[data-check-status="warn"]').trigger('focus')
    await flushPromises()
    document.body.dispatchEvent(new Event('pointerdown', { bubbles: true }))
    await flushPromises()
    let resolve!: (value: api.DataQualityCheckPage) => void
    vi.mocked(api.getAssetQualityChecks).mockImplementationOnce(
      () =>
        new Promise((done) => {
          resolve = done
        }),
    )
    await wrapper.get('[data-check-status="pass"]').trigger('focus')
    await flushPromises()
    await wrapper.get('[data-check-status="warn"]').trigger('focus')
    await flushPromises()
    resolve(page([check()]))
    await flushPromises()
    expect(panel()!.textContent).toContain('Customer identifier 2')
    expect(panel()!.textContent).not.toContain('Customer identifier 1')
    expect(api.getAssetQualityChecks).toHaveBeenCalledTimes(2)
  })

  it('shows loading and retry errors explicitly, with an honest inconsistency state for a nonzero badge', async () => {
    vi.mocked(api.getAssetQualityChecks).mockRejectedValueOnce(new Error('offline'))
    const warning = vi.spyOn(console, 'warn').mockImplementation(() => {})
    const { wrapper } = open()
    await wrapper.get('[data-check-status="pass"]').trigger('click')
    await flushPromises()
    expect(panel()!.querySelector('[role="alert"]')!.textContent).toContain(
      "Checks couldn't be loaded",
    )
    vi.mocked(api.getAssetQualityChecks).mockResolvedValue(page([check(1, 'not_evaluated')]))
    panel()!.querySelector<HTMLButtonElement>('[role="alert"] button')!.click()
    await flushPromises()
    expect(panel()!.textContent).toContain('No check details available')
    expect(warning).toHaveBeenCalledWith('Dataset Check count has no matching details', {
      assetId: 45,
      status: 'pass',
      expected: 2,
    })
    expect(panel()!.querySelector('.dataset-check-popover__row')).toBeNull()
  })
})
