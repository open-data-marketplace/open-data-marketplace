import { flushPromises, mount } from '@vue/test-utils'
import { beforeEach, afterEach, describe, expect, it, vi } from 'vitest'
import { ApiError } from '../../services/auth'
import { cancelQueuedScan, getScanQueue, searchQueueSources } from '../../services/scanQueue'
import { getSourceSyncRun } from '../../services/sourceSystems'
import type { ScanQueueItem } from '../../services/generated/scan_queue_item'
import type { ScanQueuePage } from '../../services/generated/scan_queue_page'
import SourceScanQueue from './SourceScanQueue.vue'

vi.mock('../../services/scanQueue', () => ({
  cancelQueuedScan: vi.fn(),
  getScanQueue: vi.fn(),
  searchQueueSources: vi.fn(),
}))
vi.mock('../../services/sourceSystems', () => ({ getSourceSyncRun: vi.fn() }))
vi.mock('../../services/sourceScanProgress', () => ({
  streamSourceScanProgress: vi.fn(() => new Promise(() => {})),
  queueSourceScan: vi.fn(),
  cancelSourceScan: vi.fn(),
}))
const row: ScanQueueItem = {
  id: 1045,
  source_system_id: 2,
  source_name: 'Customer Analytics Unity Catalog',
  source_type: 'unity_catalog',
  scope_label: 'customer_data.sales',
  trigger_type: 'api',
  requested_by: 'Engineering service',
  status: 'queued',
  phase: 'queued',
  waiting_for_id: 1042,
  created_at: '2026-11-21T10:49:00',
  started_at: null,
  completed_at: null,
  can_cancel: true,
}
const running: ScanQueueItem = {
  ...row,
  id: 1042,
  status: 'running',
  started_at: '2026-11-21T10:42:00',
  phase: 'reading',
  can_cancel: false,
}
const page: ScanQueuePage = {
  items: [row, running],
  total: 2,
  summary: { running: 3, queued: 7, succeeded_today: 24, cancelled_today: 2 },
  as_of: '2026-11-21T10:53:00',
  day_started_at: '2026-11-21T00:00:00',
  selected_source: null,
}
const wrappers: ReturnType<typeof mount>[] = []
function render() {
  // Keep shared table semantics while isolating the native modal in component tests; Playwright covers its focus behavior.
  const wrapper = mount(SourceScanQueue, {
    global: {
      stubs: {
        MarketplaceConfirmationDialog: {
          name: 'MarketplaceConfirmationDialog',
          props: ['open', 'title', 'message'],
          emits: ['decide'],
          template: '<div v-if="open" role="dialog">{{ title }} {{ message }}</div>',
        },
        SourceScanProgressDialog: true,
      },
    },
  })
  wrappers.push(wrapper)
  return wrapper
}
beforeEach(() => {
  vi.useFakeTimers()
  vi.clearAllMocks()
  sessionStorage.clear()
  window.history.replaceState(null, '', '#admin/technical-metadata/scan-queue')
  vi.mocked(getScanQueue).mockResolvedValue(page)
  vi.mocked(searchQueueSources).mockResolvedValue([{ id: 2, name: row.source_name }])
})
afterEach(() => {
  for (const w of wrappers.splice(0)) w.unmount()
  vi.useRealTimers()
})

describe('Scan queue overview', () => {
  it('renders real summary, scope, requester, waiting reason and running phase', async () => {
    const w = render()
    await flushPromises()
    expect(w.get('h2').text()).toBe('Scan queue')
    expect(w.text()).toContain('Engineering service')
    expect(w.text()).toContain('Waiting for #1042')
    expect(w.text()).toContain('customer_data.sales')
    expect(w.text()).toContain('Discovering and comparing metadata')
    expect(w.findAll('.scan-queue-card strong').map((x) => x.text())).toEqual(['3', '7', '24', '2'])
    expect(w.findAll('button').filter((x) => x.text() === 'Cancel request')).toHaveLength(1)
  })
  it('requires confirmation, retains the cancelled row, and refreshes exact results', async () => {
    const w = render()
    await flushPromises()
    await w.get('button[aria-label="Cancel request #1045"]').trigger('click')
    expect(cancelQueuedScan).not.toHaveBeenCalled()
    expect(w.get('[role="dialog"]').text()).toContain('history will be retained')
    vi.mocked(cancelQueuedScan).mockResolvedValue({
      run_id: row.id,
      source_system_id: 2,
      status: 'cancelled',
      assets_discovered: 0,
      assets_created: 0,
      assets_updated: 0,
      assets_unchanged: 0,
      relationships_created: 0,
      assets_marked_missing: 0,
      error_code: null,
      error_message: null,
    })
    vi.mocked(getScanQueue).mockResolvedValue({
      ...page,
      items: [{ ...row, status: 'cancelled', can_cancel: false }, running],
    })
    w.findComponent({ name: 'MarketplaceConfirmationDialog' }).vm.$emit('decide', true)
    await flushPromises()
    expect(cancelQueuedScan).toHaveBeenCalledWith(1045)
    expect(w.text()).toContain('Cancelled before starting')
    expect(w.text()).toContain('history is retained')
  })
  it('keeps queued work when confirmation is dismissed', async () => {
    const w = render()
    await flushPromises()
    await w.get('button[aria-label="Cancel request #1045"]').trigger('click')
    w.findComponent({ name: 'MarketplaceConfirmationDialog' }).vm.$emit('decide', false)
    await flushPromises()
    expect(cancelQueuedScan).not.toHaveBeenCalled()
  })
  it('reports a cancellation race instead of pretending running work was cancelled', async () => {
    const w = render()
    await flushPromises()
    vi.mocked(cancelQueuedScan).mockRejectedValue(new ApiError('started meanwhile', 409))
    await w.get('button[aria-label="Cancel request #1045"]').trigger('click')
    w.findComponent({ name: 'MarketplaceConfirmationDialog' }).vm.$emit('decide', true)
    await flushPromises()
    expect(w.get('[role="alert"]').text()).toContain('It was not cancelled')
  })
  it('sends search and filters to the server and resets paging', async () => {
    const w = render()
    await flushPromises()
    await w.get('input[aria-label="Search scan requests"]').setValue('Claims')
    await w.get('select[aria-label="Scan status"]').setValue('succeeded')
    await w.get('select[aria-label="Scan trigger"]').setValue('scheduled')
    await vi.advanceTimersByTimeAsync(300)
    await flushPromises()
    expect(getScanQueue).toHaveBeenLastCalledWith(
      expect.objectContaining({
        search: 'Claims',
        status: 'succeeded',
        trigger: 'scheduled',
        offset: 0,
      }),
      expect.any(AbortSignal),
    )
  })
  it('does not manufacture zero counters or an empty success when the first request fails', async () => {
    vi.mocked(getScanQueue).mockRejectedValue(new Error('network failure'))
    const w = render()
    await flushPromises()
    expect(w.get('[role="alert"]').text()).toContain('Unable to refresh')
    expect(w.findAll('.scan-queue-card strong').every((x) => x.text() === '—')).toBe(true)
    expect(w.text()).not.toContain('No scan requests match')
  })
  it('polls without submitting scans and stops on unmount', async () => {
    const w = render()
    await flushPromises()
    await vi.advanceTimersByTimeAsync(5100)
    await flushPromises()
    expect(getScanQueue).toHaveBeenCalledTimes(2)
    w.unmount()
    await vi.advanceTimersByTimeAsync(10000)
    expect(getScanQueue).toHaveBeenCalledTimes(2)
    expect(getSourceSyncRun).not.toHaveBeenCalled()
  })
})
