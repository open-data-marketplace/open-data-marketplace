import { defineComponent, ref } from 'vue'
import { flushPromises, mount } from '@vue/test-utils'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { useSourceScanProgress } from './useSourceScanProgress'
import { ApiError } from '../services/auth'
import { getSourceSystem } from '../services/sourceSystems'
import {
  cancelSourceScan,
  streamSourceScanProgress,
  queueSourceScan,
} from '../services/sourceScanProgress'
import type { ScanProgressRead } from '../services/generated/scan_progress_read'
import type { SourceSystemSyncRunRead } from '../services/generated/source_system_sync_run_read'

vi.mock('../services/sourceSystems', () => ({
  getSourceSystem: vi.fn(),
}))
vi.mock('../services/sourceScanProgress', () => ({
  queueSourceScan: vi.fn(),
  streamSourceScanProgress: vi.fn(),
  cancelSourceScan: vi.fn(),
}))
const accepted: SourceSystemSyncRunRead = {
  id: 5,
  source_system_id: 1,
  trigger_type: 'manual',
  status: 'queued',
  scope_json: null,
  started_at: null,
  completed_at: null,
  heartbeat_at: null,
  assets_discovered: 0,
  assets_created: 0,
  assets_updated: 0,
  assets_unchanged: 0,
  relationships_created: 0,
  attributes_updated: 0,
  assets_marked_missing: 0,
  databases_discovered: 0,
  schemas_discovered: 0,
  tables_discovered: 0,
  views_discovered: 0,
  columns_discovered: 0,
  error_code: null,
  error_message: null,
  created_at: '',
  updated_at: '',
}
const snapshot: ScanProgressRead = {
  run_id: 5,
  source_system_id: 1,
  sequence: 1,
  phase: 'reading',
  activities: [
    {
      sequence: 1,
      at: '2026-11-09T10:00:00Z',
      phase: 'reading',
      level: 'info',
      message: 'Reading metadata.',
    },
  ],
  status: 'running',
  assets_discovered: 2,
  assets_created: 1,
  assets_updated: 0,
  assets_unchanged: 1,
  relationships_created: 0,
  assets_marked_missing: 0,
  error_code: null,
  error_message: null,
}
const wrappers: ReturnType<typeof mount>[] = []
function setup() {
  // A tiny owner gives the composable its real mount/unmount lifetime without rendering scan fixtures.
  const run = ref<SourceSystemSyncRunRead | null>(null)
  const sourceId = ref(1)
  const terminal = vi.fn(async () => undefined)
  let controls!: ReturnType<typeof useSourceScanProgress>
  wrappers.push(
    mount(
      defineComponent({
        setup() {
          controls = useSourceScanProgress(() => sourceId.value, run, terminal)
          return () => null
        },
      }),
    ),
  )
  return { run, terminal, controls, sourceId }
}
beforeEach(() => {
  vi.resetAllMocks()
  vi.mocked(streamSourceScanProgress).mockImplementation(() => new Promise<void>(() => {}))
  vi.mocked(queueSourceScan).mockResolvedValue(accepted)
})
afterEach(() => {
  wrappers.splice(0).forEach((wrapper) => wrapper.unmount())
})
describe('scan observation lifetime', () => {
  it('ignores late enqueue responses after navigating to another source', async () => {
    // The accepted job may continue elsewhere, but cannot become the new source's tracked run.
    let accept!: (run: SourceSystemSyncRunRead) => void
    vi.mocked(queueSourceScan).mockReturnValue(
      new Promise((resolve) => {
        accept = resolve
      }),
    )
    const { controls, run, sourceId } = setup()
    const start = controls.start()
    sourceId.value = 2
    controls.reset()
    accept(accepted)
    await start
    expect(run.value).toBeNull()
    expect(controls.open.value).toBe(false)
    expect(controls.submitting.value).toBe(false)
    expect(streamSourceScanProgress).not.toHaveBeenCalled()
  })

  it('opens synchronously, queues once across repeated clicks and closes without aborting', async () => {
    let accept!: (run: SourceSystemSyncRunRead) => void
    vi.mocked(queueSourceScan).mockReturnValue(
      new Promise((resolve) => {
        accept = resolve
      }),
    )
    const { controls } = setup()
    const start = controls.start()
    expect(controls.open.value).toBe(true)
    expect(controls.submitting.value).toBe(true)
    await controls.start()
    expect(queueSourceScan).toHaveBeenCalledTimes(1)
    accept(accepted)
    await start
    controls.open.value = false
    expect(vi.mocked(streamSourceScanProgress).mock.calls[0][3].aborted).toBe(false)
    await controls.start()
    expect(controls.open.value).toBe(true)
    expect(queueSourceScan).toHaveBeenCalledTimes(1)
  })
  it('queues another request only through the explicit action', async () => {
    const { controls, run } = setup()
    await controls.start()
    vi.mocked(queueSourceScan).mockResolvedValueOnce({ ...accepted, id: 6 })
    await controls.start(true)
    expect(queueSourceScan).toHaveBeenCalledTimes(2)
    expect(run.value?.id).toBe(6)
    expect(vi.mocked(queueSourceScan).mock.calls[0][1]).not.toEqual(
      vi.mocked(queueSourceScan).mock.calls[1][1],
    )
  })
  it('reuses the request key after an uncertain submission', async () => {
    vi.mocked(queueSourceScan).mockRejectedValueOnce(new Error('lost acknowledgement'))
    const { controls } = setup()
    await controls.start()
    await controls.start()
    expect(vi.mocked(queueSourceScan).mock.calls[0][1]).toEqual(
      vi.mocked(queueSourceScan).mock.calls[1][1],
    )
  })
  it('reconnects to the same run, replaces replayed snapshots and keeps counters separate', async () => {
    vi.mocked(streamSourceScanProgress)
      .mockRejectedValueOnce(new Error('private transport detail'))
      .mockImplementation(() => new Promise<void>(() => {}))
    const { run, controls } = setup()
    await controls.start()
    await flushPromises()
    expect(controls.connectionError.value).toContain('may still be running')
    controls.reconnect()
    const receive = vi.mocked(streamSourceScanProgress).mock.calls[1][2]
    receive(snapshot)
    receive(snapshot)
    expect(controls.progress.value?.activities).toHaveLength(1)
    expect(run.value?.assets_created).toBe(1)
    expect(run.value?.assets_updated).toBe(0)
    expect(run.value?.assets_discovered).toBe(2)
    expect(queueSourceScan).toHaveBeenCalledTimes(1)
    expect(controls.connectionError.value).toBe('')
  })
  it.each(['succeeded', 'partially_succeeded', 'failed', 'cancelled'] as const)(
    'keeps a closed dialog closed at %s and retains final progress',
    async (status) => {
      const { controls, terminal, run } = setup()
      await controls.start()
      controls.open.value = false
      vi.mocked(streamSourceScanProgress).mock.calls[0][2]({
        ...snapshot,
        status,
        phase: status === 'failed' ? 'failed' : 'completed',
      })
      await flushPromises()
      expect(run.value?.status).toBe(status)
      expect(controls.open.value).toBe(false)
      expect(controls.progress.value?.status).toBe(status)
      expect(terminal).toHaveBeenCalledOnce()
    },
  )
  it('does not adopt another request after an idempotency conflict', async () => {
    vi.mocked(queueSourceScan).mockRejectedValue(new ApiError('Conflict', 409))
    const { controls, run } = setup()
    await controls.start()
    expect(run.value).toBeNull()
    expect(controls.startError.value).toContain('Unable to queue')
    expect(getSourceSystem).not.toHaveBeenCalled()
    expect(queueSourceScan).toHaveBeenCalledTimes(1)
  })
  it('sanitizes rejected starts without opening observation', async () => {
    vi.mocked(queueSourceScan).mockRejectedValue(new ApiError('secret driver data', 403))
    const { controls } = setup()
    await controls.start()
    expect(controls.startError.value).toContain('Unable to queue')
    expect(controls.startError.value).not.toContain('secret')
    expect(streamSourceScanProgress).not.toHaveBeenCalled()
  })
})

it('cancels the retained run and ignores a response after navigation', async () => {
  // A late cancellation acknowledgement belongs to its original source, never a newly visited page.
  const { run, controls, terminal } = setup()
  run.value = { ...accepted }
  vi.mocked(cancelSourceScan).mockResolvedValue({ ...snapshot, status: 'cancelled' })
  await controls.cancel()
  expect(cancelSourceScan).toHaveBeenCalledWith(1, 5)
  expect(terminal).toHaveBeenCalledWith('cancelled')
  expect(run.value.status).toBe('cancelled')
  let release!: (value: ScanProgressRead) => void
  vi.mocked(cancelSourceScan).mockImplementation(
    () =>
      new Promise((resolve) => {
        release = resolve
      }),
  )
  run.value = { ...accepted }
  const pending = controls.cancel()
  controls.reset()
  release({ ...snapshot, status: 'cancelled' })
  await pending
  expect(run.value).toBeNull()
  expect(controls.progress.value).toBeNull()
})
