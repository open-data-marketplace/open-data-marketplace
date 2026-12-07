import { flushPromises, mount } from '@vue/test-utils'
import { afterEach, describe, expect, it, vi } from 'vitest'
import SourceScanScopes from './SourceScanScopes.vue'
import { getSourceScanScopes } from '../../services/sourceScanProgress'
import type { ScanScopeProgressPage } from '../../services/generated/scan_scope_progress_page'

vi.mock('../../services/sourceScanProgress', () => ({ getSourceScanScopes: vi.fn() }))
const read = vi.mocked(getSourceScanScopes)
const result: ScanScopeProgressPage = {
  available: true,
  total: 1,
  items: [
    {
      scope_id: 'unity_catalog://source/finance/customer',
      catalog_name: 'finance',
      schema_name: 'customer',
      status: 'completed',
      discovered: 100,
      created: 0,
      updated: 0,
      unchanged: 100,
      started_at: '2026-11-18T10:00:00Z',
      completed_at: '2026-11-18T10:00:01.800Z',
      duration_ms: 1800,
    },
  ],
}
let wrapper: ReturnType<typeof mount>
afterEach(() => {
  wrapper?.unmount()
  vi.useRealTimers()
  vi.resetAllMocks()
})
describe('committed scope snapshots', () => {
  it('replaces replayed snapshots and preserves filters through live refreshes', async () => {
    read.mockResolvedValue(result)
    wrapper = mount(SourceScanScopes, {
      props: { sourceId: 18, runId: 5, revision: 1, runStatus: 'running', active: true },
    })
    await flushPromises()
    expect(wrapper.findAll('tbody tr')).toHaveLength(1)
    expect(
      wrapper
        .findAll('tbody td')
        .map((cell) => cell.text())
        .slice(3, 7),
    ).toEqual(['100', '0', '0', '100'])
    vi.useFakeTimers()
    await wrapper.get('input[type=search]').setValue('finance')
    await wrapper.get('select').setValue('completed')
    await wrapper.get('input[type=checkbox]').setValue(true)
    await vi.advanceTimersByTimeAsync(200)
    await wrapper.setProps({ revision: 2 })
    await flushPromises()
    expect(read).toHaveBeenLastCalledWith(
      18,
      5,
      { search: 'finance', status: 'completed', changesOnly: true, offset: 0 },
      expect.any(AbortSignal),
    )
    expect(wrapper.findAll('tbody tr')).toHaveLength(1)
    expect(wrapper.findAll('tbody td')[3].text()).toBe('100')
    expect((wrapper.get('input[type=search]').element as HTMLInputElement).value).toBe('finance')
    const calls = read.mock.calls.length
    await wrapper.setProps({ runStatus: 'failed' })
    await flushPromises()
    expect(read).toHaveBeenCalledTimes(calls + 1)
  })
  it('keeps bounded page navigation and surfaces read failures with retry', async () => {
    read
      .mockResolvedValueOnce({ ...result, total: 101 })
      .mockRejectedValueOnce(new Error('offline'))
      .mockResolvedValue(result)
    wrapper = mount(SourceScanScopes, {
      props: { sourceId: 18, runId: 5, revision: 1, active: true },
    })
    await flushPromises()
    await wrapper
      .findAll('button')
      .find((button) => button.text() === 'Next')!
      .trigger('click')
    await flushPromises()
    expect(wrapper.get('[role=alert]').text()).toContain('Scope progress is unavailable')
    await wrapper
      .findAll('button')
      .find((button) => button.text() === 'Retry')!
      .trigger('click')
    await flushPromises()
    expect(wrapper.find('[role=alert]').exists()).toBe(false)
    expect(read).toHaveBeenLastCalledWith(
      18,
      5,
      expect.objectContaining({ offset: 50 }),
      expect.any(AbortSignal),
    )
  })
  it('does not request hidden tabs and cancels outdated reads', async () => {
    read.mockResolvedValue(result)
    wrapper = mount(SourceScanScopes, {
      props: { sourceId: 18, runId: 5, revision: 1, active: false },
    })
    expect(read).not.toHaveBeenCalled()
    await wrapper.setProps({ active: true })
    await flushPromises()
    const signal = read.mock.calls[0][3]
    await wrapper.setProps({ active: false })
    expect(signal.aborted).toBe(true)
    await wrapper.setProps({ revision: 2 })
    expect(read).toHaveBeenCalledTimes(1)
  })
})
