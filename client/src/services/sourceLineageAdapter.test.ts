import { beforeEach, expect, it, vi } from 'vitest'
import { request } from './auth'
import {
  extractLineage,
  getLineageSchedule,
  setLineageSchedule,
  testLineageAdapter,
} from './sourceLineageAdapter'
vi.mock('./auth', () => ({ request: vi.fn(async () => ({})) }))
beforeEach(() => vi.clearAllMocks())
it('uses lineage-only queue, test and schedule contracts', async () => {
  // These actions must not invoke ordinary sync or SQL-enrichment endpoints.
  const controller = new AbortController()
  await extractLineage(42)
  await testLineageAdapter(42, controller.signal)
  await getLineageSchedule(42, controller.signal)
  await setLineageSchedule(42, { is_enabled: true, interval_minutes: 5 })
  expect(vi.mocked(request).mock.calls.map((call) => call[0])).toEqual([
    '/source-systems/42/lineage/extract',
    '/source-systems/42/lineage/test',
    '/source-systems/42/lineage/schedule',
    '/source-systems/42/lineage/schedule',
  ])
  expect(request).toHaveBeenLastCalledWith('/source-systems/42/lineage/schedule', 'PUT', {
    is_enabled: true,
    interval_minutes: 5,
  })
})
