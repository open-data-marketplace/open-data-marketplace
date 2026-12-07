import { flushPromises, mount } from '@vue/test-utils'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import SourceScanHistory from './SourceScanHistory.vue'
import { listPublicSourceSyncRuns, listSourceSyncRuns } from '../../services/sourceSystems'
import { setAnonymousVisitor } from '../../services/accessState'
import type { SourceSystemSyncRunRead as Run } from '../../services/generated/source_system_sync_run_read'
import { scanChanges, scanDuration } from './scanHistory'
import { getSourceScanProgress } from '../../services/sourceScanProgress'
vi.mock('../../services/sourceSystems', () => ({
  listSourceSyncRuns: vi.fn(),
  listPublicSourceSyncRuns: vi.fn(),
}))
vi.mock('../../services/sourceScanProgress', () => ({ getSourceScanProgress: vi.fn() }))
// Complete public records keep zero, unknown and partial execution evidence distinct.
function run(id: number, values: Partial<Run> = {}): Run {
  return {
    id,
    source_system_id: 18,
    trigger_type: 'manual',
    status: 'succeeded',
    scope_json: null,
    created_at: '2026-11-14T20:44:00Z',
    updated_at: '2026-11-14T20:48:53Z',
    started_at: '2026-11-14T20:44:00Z',
    completed_at: '2026-11-14T20:48:53Z',
    heartbeat_at: null,
    assets_discovered: 100,
    assets_created: 0,
    assets_updated: 0,
    assets_unchanged: 100,
    relationships_created: 0,
    attributes_updated: 0,
    assets_marked_missing: 0,
    databases_discovered: 1,
    schemas_discovered: 2,
    tables_discovered: 12,
    views_discovered: 7,
    columns_discovered: 30,
    error_code: null,
    error_message: null,
    lineage_snapshot: { import_lineage: false },
    ...values,
  }
}
let data: Run[]
beforeEach(() => {
  data = Array.from({ length: 17 }, (_, i) => run(17 - i))
  vi.mocked(listSourceSyncRuns).mockImplementation(async (_id, offset = 0, limit = 8, status) => {
    const rows = status ? data.filter((r) => r.status === status) : data
    return { items: rows.slice(offset, offset + limit), total: rows.length }
  })
})
afterEach(() => {
  setAnonymousVisitor(false)
  vi.clearAllMocks()
  vi.useRealTimers()
})
function history() {
  // Mount the actual history view rather than a surrogate table renderer.
  return mount(SourceScanHistory, { props: { systemId: 18, refreshKey: 0 } })
}
async function debounce() {
  // Filter changes invalidate old requests before the debounced network read starts.
  await vi.advanceTimersByTimeAsync(251)
  await flushPromises()
}
describe('compact Source System scan history', () => {
  it('loads retained technical diagnostics only on demand and exposes retry failures', async () => {
    vi.mocked(getSourceScanProgress)
      .mockRejectedValueOnce(new Error('Unavailable'))
      .mockResolvedValueOnce({
        run_id: 17,
        source_system_id: 18,
        sequence: 10,
        phase: 'completed',
        status: 'succeeded',
        activities: [
          {
            sequence: 10,
            at: '2026-11-14T20:48:53Z',
            phase: 'completed',
            message: 'Scan completed.',
          },
        ],
        assets_discovered: 100,
        assets_created: 0,
        assets_updated: 0,
        assets_unchanged: 100,
        relationships_created: 0,
        assets_marked_missing: 0,
        error_code: null,
        error_message: null,
      })
    const w = history()
    await flushPromises()
    await w.get('[aria-label="Toggle details for scan 17"]').trigger('click')
    expect(getSourceScanProgress).not.toHaveBeenCalled()
    const disclosure = w.get('.source-scan-diagnostics')
    disclosure.element.setAttribute('open', '')
    await vi.waitFor(() =>
      expect(disclosure.get('[role=alert]').text()).toContain('Technical activity is unavailable'),
    )
    await disclosure.get('button').trigger('click')
    await flushPromises()
    expect(getSourceScanProgress).toHaveBeenLastCalledWith(18, 17, expect.any(AbortSignal))
    expect(disclosure.text()).toContain('Scan completed.')
    expect(disclosure.text()).toContain('Showing the most recent 1 event.')
    disclosure.element.removeAttribute('open')
    await disclosure.trigger('toggle')
    disclosure.element.setAttribute('open', '')
    await disclosure.trigger('toggle')
    expect(getSourceScanProgress).toHaveBeenCalledTimes(2)
    w.unmount()
  })
  it('does not invent enabled lineage from an empty historical outcome', async () => {
    data = [run(17, { lineage_snapshot: null, lineage_result: {} })]
    const w = history()
    await flushPromises()
    await w.get('[aria-label="Toggle details for scan 17"]').trigger('click')
    expect(w.get('.scan-execution-stats').text()).toContain('Not recorded')
    expect(w.find('.source-lineage-result').exists()).toBe(false)
    w.unmount()
  })
  it('uses latest execution KPIs, collapsed rows and independent database/view details', async () => {
    const w = history()
    await flushPromises()
    expect(w.findAll('.scan-row')).toHaveLength(8)
    expect(w.find('.scan-details-row').exists()).toBe(false)
    expect(
      w
        .findAll('.scan-kpi')
        .map((v) => v.text())
        .join(' '),
    ).toContain('4m 53s')
    await w.get('[aria-label="Toggle details for scan 17"]').trigger('click')
    expect(w.get('.scan-details-row').text()).toContain(
      'Previously imported relationships are preserved.',
    )
    expect(w.find('.source-lineage-result').exists()).toBe(false)
    expect(w.get('.scan-more-details').text()).toContain('Databases1')
    expect(w.get('.scan-more-details').text()).toContain('Views7')
    await w.get('[aria-label="Toggle details for scan 16"]').trigger('click')
    expect(w.find('#scan-details-17').exists()).toBe(false)
    expect(w.find('#scan-details-16').exists()).toBe(true)
    await w.get('[aria-label="Toggle details for scan 16"]').trigger('click')
    expect(w.find('.scan-details-row').exists()).toBe(false)
    w.unmount()
  })
  it('keeps every enabled lineage metric and safe failure diagnostics accessible', async () => {
    data[0] = run(17, {
      status: 'failed',
      error_code: 'provider_failed',
      error_message: 'Connection unavailable',
      lineage_snapshot: { import_lineage: true },
      lineage_result: {
        status: 'partial',
        observations_fetched: 20,
        observations_deduplicated: 3,
        relationships_created: 4,
        relationships_refreshed: 5,
        unresolved_endpoints: 6,
        excluded_endpoints: 7,
        external_endpoints: 8,
        unsupported_capability: 9,
        errors: 2,
        diagnostics: ['permission_denied'],
        complete: false,
      },
    })
    const w = history()
    await flushPromises()
    await w.get('[aria-label="Toggle details for scan 17"]').trigger('click')
    const text = w.get('.scan-details-row').text()
    for (const value of [
      '20 observations',
      '4 relationships created',
      '5 refreshed',
      '3 duplicates ignored',
      '6 unresolved',
      '7 excluded',
      '8 external',
      '9 unsupported',
      '2 errors',
      'permission denied',
      'provider_failed',
    ])
      expect(text).toContain(value)
    expect(text).not.toContain('Connection unavailable')
    expect(w.find('.marketplace-status-badge--danger').exists()).toBe(true)
    w.unmount()
  })
  it('preserves server pagination and latest KPIs when browsing old executions', async () => {
    data[8] = run(9, { tables_discovered: 99 })
    const w = history()
    await flushPromises()
    await w
      .findAll('.metadata-pagination button')
      .find((b) => b.text() === 'Next')!
      .trigger('click')
    await flushPromises()
    expect(listSourceSyncRuns).toHaveBeenCalledWith(18, 8, 8, undefined)
    expect(w.findAll('.scan-row')[0]?.text()).toContain('99')
    expect(w.findAll('.scan-kpi')[2]?.text()).toContain('12')
    w.unmount()
  })
  it('uses backend status filtering, including partial outcomes, without changing latest summary', async () => {
    vi.useFakeTimers()
    data[12] = run(5, { status: 'partially_succeeded' })
    const w = history()
    await flushPromises()
    await w.get('select').setValue('partially_succeeded')
    await debounce()
    expect(listSourceSyncRuns).toHaveBeenCalledWith(18, 0, 8, 'partially_succeeded')
    expect(w.findAll('.scan-row')).toHaveLength(1)
    expect(w.findAll('.scan-kpi')[0]?.text()).toContain('Succeeded')
    w.unmount()
  })
  it('searches beyond the first API page and reuses complete search evidence', async () => {
    vi.useFakeTimers()
    data = Array.from({ length: 105 }, (_, i) =>
      run(105 - i, { trigger_type: i === 104 ? 'scheduled' : 'manual' }),
    )
    const w = history()
    await flushPromises()
    await w.get('input').setValue('Scheduled')
    await debounce()
    expect(listSourceSyncRuns).toHaveBeenCalledWith(18, 100, 100, undefined)
    expect(w.findAll('.scan-row')).toHaveLength(1)
    expect(w.find('[aria-label="Toggle details for scan 1"]').exists()).toBe(true)
    await w.get('input').setValue('no-match')
    await debounce()
    expect(w.text()).toContain('No scans match your filters.')
    w.unmount()
  })
  it('fails explicitly on incomplete search instead of presenting a partial result', async () => {
    vi.useFakeTimers()
    vi.mocked(listSourceSyncRuns).mockImplementation(async (_id, _offset, limit) => {
      if (limit === 100) throw new Error('unavailable')
      return { items: data.slice(0, 8), total: 105 }
    })
    const w = history()
    await flushPromises()
    await w.get('input').setValue('Manual')
    await debounce()
    expect(w.get('[role="alert"]').text()).toContain('complete scan history')
    expect(w.findAll('.scan-row')).toHaveLength(0)
    w.unmount()
  })
  it('uses existing live progress without adding history polling or expanding rows', async () => {
    data = [run(17, { status: 'queued', started_at: null, completed_at: null })]
    const w = history()
    await flushPromises()
    const calls = vi.mocked(listSourceSyncRuns).mock.calls.length
    await w.setProps({
      liveRun: run(17, {
        status: 'running',
        started_at: null,
        completed_at: null,
        assets_created: 8,
      }),
    })
    expect(w.get('.scan-row').text()).toContain('Running')
    expect(w.get('.scan-row').text()).toContain('8 asset changes')
    expect(w.findAll('.scan-kpi')[0]?.text()).toContain('Running')
    expect(listSourceSyncRuns).toHaveBeenCalledTimes(calls)
    w.unmount()
  })
  it('rejects a stale response after a filter revision', async () => {
    vi.useFakeTimers()
    const w = history()
    await flushPromises()
    let release!: (value: { items: Run[]; total: number }) => void
    vi.mocked(listSourceSyncRuns).mockImplementationOnce(
      () =>
        new Promise((resolve) => {
          release = resolve
        }),
    )
    await w.get('[aria-label="Refresh scan history"]').trigger('click')
    await w.get('input').setValue('not-present')
    release({ items: [run(999)], total: 1 })
    await debounce()
    expect(w.findAll('.scan-row')).toHaveLength(0)
    expect(w.text()).toContain('No scans match your filters.')
    w.unmount()
  })
  it('refreshes live records and handles empty, queued and running values truthfully', async () => {
    data = []
    const w = history()
    await flushPromises()
    expect(w.text()).toContain('No scans have been queued yet.')
    data = [run(1, { status: 'running', completed_at: null })]
    await w.get('[aria-label="Refresh scan history"]').trigger('click')
    await flushPromises()
    expect(w.text()).toContain('In progress')
    expect(w.text()).toContain('so far')
    w.unmount()
    expect(scanChanges(run(3, { relationships_created: 4 }))).toBe('4 relationship changes')
    expect(scanChanges(run(4, { domain_changes: 2 }))).toBe('2 assignment changes')
    expect(scanDuration(run(2, { status: 'queued', started_at: null, completed_at: null }))).toBe(
      '—',
    )
  })
})

it('renders completed public outcomes without operator detail controls', async () => {
  // The anonymous table consumes the reduced wire shape directly.
  setAnonymousVisitor(true)
  vi.mocked(listPublicSourceSyncRuns).mockResolvedValue({
    total: 1,
    items: [
      {
        id: 8,
        status: 'succeeded',
        created_at: '2026-11-14T20:44:00Z',
        started_at: null,
        completed_at: '2026-11-14T20:48:53Z',
        schemas_discovered: 2,
        tables_discovered: 12,
        columns_discovered: 30,
        collections_discovered: 0,
        fields_discovered: 0,
        assets_created: 3,
        assets_updated: 0,
        assets_marked_missing: 0,
      },
    ],
  })
  const wrapper = history()
  await flushPromises()
  expect(wrapper.text()).toContain('3 asset changes')
  expect(wrapper.find('[aria-label="Toggle details for scan 8"]').exists()).toBe(false)
  expect(listSourceSyncRuns).not.toHaveBeenCalled()
  expect(getSourceScanProgress).not.toHaveBeenCalled()
})
