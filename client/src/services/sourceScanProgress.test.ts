import { beforeEach, describe, expect, it, vi } from 'vitest'
import { apiFetch } from './auth'
import { streamSourceScanProgress } from './sourceScanProgress'
import type { ScanProgressRead } from './generated/scan_progress_read'

vi.mock('./auth', async (original) => ({
  ...(await original<typeof import('./auth')>()),
  apiFetch: vi.fn(),
}))
export const progressFixture: ScanProgressRead = {
  run_id: 5,
  source_system_id: 1,
  sequence: 2,
  phase: 'saving',
  activities: [
    {
      sequence: 2,
      at: '2026-11-09T10:00:00Z',
      phase: 'saving',
      level: 'info',
      message: 'Saved batch: 1 created, 0 updated, 3 unchanged.',
    },
  ],
  status: 'succeeded',
  assets_discovered: 4,
  assets_created: 1,
  assets_updated: 0,
  assets_unchanged: 3,
  relationships_created: 0,
  assets_marked_missing: 0,
  error_code: null,
  error_message: null,
}
function response(body: string) {
  // Deliberate byte splits exercise network framing without contacting a real source.
  const data = new TextEncoder().encode(body)
  return new Response(
    new ReadableStream({
      start(controller) {
        controller.enqueue(data.slice(0, 17))
        controller.enqueue(data.slice(17))
        controller.close()
      },
    }),
    { headers: { 'Content-Type': 'text/event-stream' } },
  )
}
beforeEach(() => vi.resetAllMocks())
describe('authenticated scan progress transport', () => {
  it('observes existing work through GET and accepts fragmented SSE snapshots', async () => {
    vi.mocked(apiFetch).mockResolvedValue(
      response(
        `: keepalive\r\n\r\nid: 2\r\nevent: progress\r\ndata: ${JSON.stringify(progressFixture)}\r\n\r\n`,
      ),
    )
    const receive = vi.fn()
    await streamSourceScanProgress(1, 5, receive, new AbortController().signal)
    expect(apiFetch).toHaveBeenCalledWith(
      '/source-systems/1/sync-runs/5/events',
      expect.objectContaining({ method: 'GET', credentials: 'same-origin' }),
    )
    expect(receive).toHaveBeenCalledWith(progressFixture)
  })
  it('distinguishes premature disconnect from scan failure', async () => {
    vi.mocked(apiFetch).mockResolvedValue(
      response(
        `event: progress\ndata: ${JSON.stringify({ ...progressFixture, status: 'running' })}\n\n`,
      ),
    )
    await expect(
      streamSourceScanProgress(1, 5, vi.fn(), new AbortController().signal),
    ).rejects.toThrow('interrupted')
  })
  it.each([401, 403])('rejects unauthorized observation (%s)', async (status) => {
    vi.mocked(apiFetch).mockResolvedValue(new Response('', { status }))
    await expect(
      streamSourceScanProgress(1, 5, vi.fn(), new AbortController().signal),
    ).rejects.toMatchObject({ status })
  })
  it('rejects access revocation and mixed run identities', async () => {
    vi.mocked(apiFetch)
      .mockResolvedValueOnce(response('event: access_lost\ndata: {}\n\n'))
      .mockResolvedValueOnce(
        response(
          `event: progress\ndata: ${JSON.stringify({ ...progressFixture, run_id: 99 })}\n\n`,
        ),
      )
    await expect(
      streamSourceScanProgress(1, 5, vi.fn(), new AbortController().signal),
    ).rejects.toMatchObject({ status: 403 })
    await expect(
      streamSourceScanProgress(1, 5, vi.fn(), new AbortController().signal),
    ).rejects.toThrow('Invalid progress stream')
  })
})
