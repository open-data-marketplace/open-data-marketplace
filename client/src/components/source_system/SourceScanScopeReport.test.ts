import { flushPromises, mount } from '@vue/test-utils'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import SourceScanScopeReport from './SourceScanScopeReport.vue'
import { exportScopeReport, getScopeReport } from '../../services/sourceOperationHistory'
import type { ScanScopeReportItem } from '../../services/generated/scan_scope_report_item'
import type { ScanScopeReportPage } from '../../services/generated/scan_scope_report_page'

vi.mock('../../services/sourceOperationHistory', () => ({
  getScopeReport: vi.fn(),
  exportScopeReport: vi.fn(),
}))
const row = (values: Partial<ScanScopeReportItem> = {}): ScanScopeReportItem => ({
  scope_id: 'catalog',
  parent_scope_id: null,
  name: 'bank',
  kind: 'catalog',
  status: 'completed',
  started_at: '2026-12-01T10:00:00Z',
  completed_at: '2026-12-01T10:00:10Z',
  duration_seconds: 10,
  children_count: 1,
  counts: { observed: 21, created: 3, updated: 3, unchanged: 15, marked_missing: null },
  direct_counts: { observed: 1, created: 1, updated: 0, unchanged: 0, marked_missing: null },
  partial: false,
  missing_partial: true,
  missing_detection: 'withheld',
  information: 'Partial assessment',
  explanation: 'Visibility was limited.',
  milestones: [
    { key: 'first_recorded', at: '2026-12-01T10:00:00Z', label: 'First scope evidence recorded' },
  ],
  received_by_type: {},
  origin: 'retained',
  ...values,
})
const result = (
  items: ScanScopeReportItem[],
  values: Partial<ScanScopeReportPage> = {},
): ScanScopeReportPage => ({
  items,
  total: items.length,
  available: true,
  status_options: ['completed'],
  missing_assessed: false,
  ...values,
})
beforeEach(() => {
  vi.resetAllMocks()
})
afterEach(() => {
  vi.useRealTimers()
})
describe('retained scope report', () => {
  it('loads children separately from timelines and preserves recorded checkpoint labels', async () => {
    vi.mocked(getScopeReport)
      .mockResolvedValueOnce(result([row()]))
      .mockResolvedValueOnce(
        result([
          row({
            scope_id: 'catalog/public',
            parent_scope_id: 'catalog',
            kind: 'schema',
            name: 'public',
            children_count: 0,
          }),
        ]),
      )
    const view = mount(SourceScanScopeReport, { props: { sourceId: 42, operationId: 108 } })
    expect(view.text()).toContain('Loading scope results')
    await flushPromises()
    await view.get('[aria-label="Expand children of bank"]').trigger('click')
    await flushPromises()
    expect(getScopeReport).toHaveBeenLastCalledWith(
      42,
      108,
      expect.objectContaining({ parent_scope_id: 'catalog', offset: 0 }),
      expect.any(AbortSignal),
    )
    await view.get('[aria-label="Show timeline for public"]').trigger('click')
    expect(view.text()).toContain('Processing timeline · bank / public')
    expect(view.text()).toContain('First scope evidence recorded')
    expect(view.text()).not.toContain('Started reading')
    expect(getScopeReport).toHaveBeenCalledTimes(2)
    await view.get('[aria-label="Show timeline for bank"]').trigger('click')
    expect(view.findAll('.scope-timeline')).toHaveLength(2)
    expect(view.emitted('assessment')).toEqual([[false]])
    view.unmount()
  })
  it('uses server filters and pagination and exports the current filtered selection', async () => {
    vi.useFakeTimers()
    vi.mocked(getScopeReport).mockResolvedValue(result([row()], { total: 30 }))
    const view = mount(SourceScanScopeReport, { props: { sourceId: 42, operationId: 108 } })
    await flushPromises()
    await view.get('[aria-label="Scope page size"]').setValue(10)
    await view
      .findAll('button')
      .find((button) => button.text() === 'Next scopes')!
      .trigger('click')
    await flushPromises()
    expect(getScopeReport).toHaveBeenLastCalledWith(
      42,
      108,
      expect.objectContaining({ limit: 10, offset: 10 }),
      expect.any(AbortSignal),
    )
    await view.get('input[type="search"]').setValue('finance')
    await vi.advanceTimersByTimeAsync(250)
    await flushPromises()
    await view.get('input[type="checkbox"]').setValue(true)
    await view.get('[aria-label="Scope status"]').setValue('completed')
    await view.get('[aria-label="Sort scopes"]').setValue('name')
    await flushPromises()
    expect(getScopeReport).toHaveBeenLastCalledWith(
      42,
      108,
      expect.objectContaining({
        search: 'finance',
        offset: 0,
        changes_only: true,
        status: 'completed',
        sort: 'name',
      }),
      expect.any(AbortSignal),
    )
    await view
      .findAll('button')
      .find((button) => button.text() === 'Export filtered CSV')!
      .trigger('click')
    expect(exportScopeReport).toHaveBeenCalledWith(
      42,
      108,
      expect.objectContaining({ search: 'finance', changes_only: true, status: 'completed' }),
      expect.any(AbortSignal),
    )
    view.unmount()
  })
  it('keeps legacy unknowns explicit and provides recoverable loading/export errors', async () => {
    vi.mocked(getScopeReport)
      .mockRejectedValueOnce(new Error('Access unavailable'))
      .mockResolvedValue(
        result([
          row({
            children_count: 0,
            origin: 'legacy',
            milestones: [],
            counts: {},
            started_at: null,
            completed_at: null,
            duration_seconds: null,
          }),
        ]),
      )
    const view = mount(SourceScanScopeReport, { props: { sourceId: 42, operationId: 108 } })
    await flushPromises()
    expect(view.get('[role="alert"]').text()).toContain('Access unavailable')
    await view
      .findAll('button')
      .find((button) => button.text() === 'Retry scope results')!
      .trigger('click')
    await flushPromises()
    expect(view.text()).toContain('Not assessed')
    expect(view.text()).toContain('Not recorded')
    await view.get('[aria-label="Show timeline for bank"]').trigger('click')
    expect(view.text()).toContain('Phase milestones were not retained')
    vi.mocked(exportScopeReport).mockRejectedValue(new Error('Export unavailable'))
    await view
      .findAll('button')
      .find((button) => button.text() === 'Export filtered CSV')!
      .trigger('click')
    await flushPromises()
    expect(view.get('[role="alert"]').text()).toContain('Export unavailable')
    view.unmount()
  })
})
