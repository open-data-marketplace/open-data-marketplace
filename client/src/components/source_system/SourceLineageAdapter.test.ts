import { flushPromises, mount } from '@vue/test-utils'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import SourceLineageAdapter from './SourceLineageAdapter.vue'
import * as lineage from '../../services/sourceLineageAdapter'
import { getSourceSyncRun } from '../../services/sourceSystems'
import type { SourceSystemSyncRunRead } from '../../services/generated/source_system_sync_run_read'
import type { LineageScheduleRead } from '../../services/generated/lineage_schedule_read'
vi.mock('../../services/sourceLineageAdapter', () => ({
  extractLineage: vi.fn(),
  getLineageSchedule: vi.fn(),
  setLineageSchedule: vi.fn(),
  testLineageAdapter: vi.fn(),
}))
vi.mock('../../services/sourceSystems', () => ({ getSourceSyncRun: vi.fn() }))
const schedule: LineageScheduleRead = {
  source_system_id: 42,
  is_enabled: false,
  interval_minutes: 60,
  next_run_at: null,
  last_enqueued_at: null,
}
function run(status: SourceSystemSyncRunRead['status'] = 'succeeded'): SourceSystemSyncRunRead {
  // Lineage shares ordinary job lifecycle fields without reporting metadata imports.
  return {
    id: 71,
    source_system_id: 42,
    job_kind: 'lineage',
    trigger_type: 'manual',
    status,
    scope_json: null,
    started_at: null,
    completed_at: null,
    heartbeat_at: null,
    assets_discovered: 0,
    assets_created: 0,
    assets_updated: 0,
    assets_unchanged: 0,
    relationships_created: 2,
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
}
const mounted: ReturnType<typeof mount>[] = []
function panel(props = {}) {
  const view = mount(SourceLineageAdapter, {
    props: {
      systemId: 42,
      declaredEnabled: true,
      runtimeEnabled: false,
      configurationReady: true,
      ...props,
    },
  })
  mounted.push(view)
  return view
}
beforeEach(() => {
  vi.clearAllMocks()
  vi.mocked(lineage.getLineageSchedule).mockResolvedValue(schedule)
  vi.mocked(lineage.setLineageSchedule).mockResolvedValue({
    ...schedule,
    is_enabled: true,
    interval_minutes: 5,
  })
  vi.mocked(lineage.testLineageAdapter).mockResolvedValue({
    success: true,
    code: 'empty',
    message: 'Lineage access verified; no events returned.',
    action: 'No dependencies were inferred.',
    rows: 0,
  })
  vi.mocked(lineage.extractLineage).mockResolvedValue(run('queued'))
  vi.mocked(getSourceSyncRun).mockResolvedValue(run())
})
afterEach(() => {
  for (const view of mounted.splice(0)) view.unmount()
  vi.useRealTimers()
})
describe('standalone lineage adapter', () => {
  it('tests and queues lineage independently from structural or SQL-enrichment work', async () => {
    // Existing provider controls govern this action even when SQL metadata enrichment is disabled.
    const view = panel()
    await flushPromises()
    await view
      .findAll('button')
      .find((button) => button.text() === 'Test lineage')!
      .trigger('click')
    await flushPromises()
    expect(lineage.testLineageAdapter).toHaveBeenCalledWith(42, expect.any(AbortSignal))
    expect(view.text()).toContain('No dependencies were inferred.')
    await view
      .findAll('button')
      .find((button) => button.text() === 'Run lineage')!
      .trigger('click')
    await flushPromises()
    expect(lineage.extractLineage).toHaveBeenCalledOnce()
    expect(lineage.extractLineage).toHaveBeenCalledWith(42)
    expect(getSourceSyncRun).toHaveBeenCalledWith(42, 71, expect.any(AbortSignal))
    expect(view.text()).toContain('Lineage extraction #71')
    expect(view.text()).toContain('Succeeded')
  })
  it('saves its own schedule only after explicit submission and keeps edits on failure', async () => {
    // Administrators control lineage timing without changing the metadata scan interval.
    const view = panel()
    await flushPromises()
    await view.get('input[type=checkbox]').setValue(true)
    await view.get('input[type=number]').setValue(5)
    expect(lineage.setLineageSchedule).not.toHaveBeenCalled()
    await view.get('form').trigger('submit')
    await flushPromises()
    expect(lineage.setLineageSchedule).toHaveBeenCalledWith(42, {
      is_enabled: true,
      interval_minutes: 5,
    })
    expect(view.text()).toContain('Lineage schedule saved.')
    vi.mocked(lineage.setLineageSchedule).mockRejectedValueOnce(new Error('unavailable'))
    await view.get('input[type=number]').setValue(10)
    await view.get('form').trigger('submit')
    await flushPromises()
    expect((view.get('input[type=number]').element as HTMLInputElement).value).toBe('10')
    expect(view.get('[role=alert]').text()).toContain('Your changes are still here')
  })
  it('blocks extraction and schedule activation without a configured provider, but permits disabling a schedule', async () => {
    // Removing provider configuration must never prevent an administrator from stopping periodic work.
    vi.mocked(lineage.getLineageSchedule).mockResolvedValueOnce({ ...schedule, is_enabled: true })
    const view = panel({ declaredEnabled: false, runtimeEnabled: false })
    await flushPromises()
    expect(
      view
        .findAll('button')
        .find((button) => button.text() === 'Run lineage')!
        .attributes('disabled'),
    ).toBeDefined()
    await view.get('form').trigger('submit')
    expect(lineage.setLineageSchedule).not.toHaveBeenCalled()
    await view.get('input[type=checkbox]').setValue(false)
    await view.get('form').trigger('submit')
    await flushPromises()
    expect(lineage.setLineageSchedule).toHaveBeenCalledWith(42, {
      is_enabled: false,
      interval_minutes: 60,
    })
  })
  it('does not poll or cancel the worker after leaving the page', async () => {
    // Closing this view aborts local observation only; the independently queued job remains valid.
    vi.useFakeTimers({ toFake: ['setTimeout', 'clearTimeout'] })
    vi.mocked(getSourceSyncRun).mockResolvedValue(run('running'))
    const view = panel()
    await flushPromises()
    await view
      .findAll('button')
      .find((button) => button.text() === 'Run lineage')!
      .trigger('click')
    await flushPromises()
    view.unmount()
    await vi.advanceTimersByTimeAsync(5000)
    expect(getSourceSyncRun).toHaveBeenCalledOnce()
    expect(lineage.extractLineage).toHaveBeenCalledOnce()
    expect(vi.mocked(getSourceSyncRun).mock.calls[0][2]?.aborted).toBe(true)
  })
})
