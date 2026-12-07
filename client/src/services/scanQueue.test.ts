import { beforeEach, describe, expect, it, vi } from 'vitest'
import { request } from './auth'
import { cancelQueuedScan, getScanQueue, searchQueueSources } from './scanQueue'
vi.mock('./auth', () => ({ request: vi.fn() }))
beforeEach(() => vi.clearAllMocks())
describe('Scan queue API', () => {
  it('encodes all filters and pagination without local filtering', async () => {
    await getScanQueue({
      search: 'Claims_%',
      sourceId: 7,
      status: 'queued',
      trigger: 'api',
      period: 'week',
      offset: 20,
    })
    const url = new URL(String(vi.mocked(request).mock.calls[0][0]), 'http://localhost')
    expect(Object.fromEntries(url.searchParams)).toEqual({
      search: 'Claims_%',
      source_id: '7',
      status: 'queued',
      trigger: 'api',
      period: 'week',
      offset: '20',
      limit: '8',
    })
  })
  it('cancels through the guarded endpoint, never DELETEs history', async () => {
    await cancelQueuedScan(42)
    expect(request).toHaveBeenCalledWith('/source-scan-queue/42/cancel', 'POST')
  })
  it('passes cancellation to remote source search', async () => {
    const abort = new AbortController()
    await searchQueueSources('Unity', abort.signal)
    expect(request).toHaveBeenCalledWith(
      '/source-scan-queue/sources?search=Unity',
      'GET',
      undefined,
      undefined,
      abort.signal,
    )
  })
})
