import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { apiFetch } from './auth'
import { downloadLogicalModelDbml } from './logicalDataModels'

vi.mock('./auth', async (importOriginal) => ({
  ...(await importOriginal<typeof import('./auth')>()),
  apiFetch: vi.fn(),
}))
const create = vi.fn(() => 'blob:dbml')
const revoke = vi.fn()
let click: ReturnType<typeof vi.spyOn>
beforeEach(() => {
  vi.useFakeTimers()
  vi.stubGlobal(
    'URL',
    class extends URL {
      static createObjectURL = create
      static revokeObjectURL = revoke
    },
  )
  click = vi.spyOn(HTMLAnchorElement.prototype, 'click').mockImplementation(() => {})
  vi.mocked(apiFetch).mockResolvedValue(
    new Response('Project model {}', {
      headers: {
        'Content-Type': 'text/plain; charset=utf-8',
        'Content-Disposition':
          'attachment; filename="policy.dbml"; filename*=UTF-8\'\'%E4%BF%9D%E9%99%BA.dbml',
      },
    }),
  )
})
afterEach(() => {
  vi.runOnlyPendingTimers()
  vi.useRealTimers()
  vi.restoreAllMocks()
  vi.unstubAllGlobals()
  vi.clearAllMocks()
})
describe('Authenticated DBML download', () => {
  it('uses the endpoint and server filename, then releases the object URL', async () => {
    const controller = new AbortController()
    let filename = ''
    click.mockImplementation(function (this: HTMLAnchorElement) {
      filename = this.download
    })
    await downloadLogicalModelDbml(7, true, controller.signal)
    expect(apiFetch).toHaveBeenCalledWith(
      '/logical-data-models/7/exports/dbml?include_external=true',
      { method: 'GET', signal: controller.signal },
    )
    expect(filename).toBe('保険.dbml')
    expect(create).toHaveBeenCalledTimes(1)
    expect(document.querySelector('a[download]')).toBeNull()
    expect(revoke).not.toHaveBeenCalled()
    vi.advanceTimersByTime(1000)
    expect(revoke).toHaveBeenCalledWith('blob:dbml')
  })
  it.each([401, 409, 413, 500])('never downloads structured %s errors', async (status) => {
    vi.mocked(apiFetch).mockResolvedValue(
      new Response(JSON.stringify({ detail: 'Export unavailable' }), {
        status,
        headers: { 'Content-Type': 'application/json' },
      }),
    )
    await expect(downloadLogicalModelDbml(7, false, new AbortController().signal)).rejects.toThrow(
      'Export unavailable',
    )
    expect(create).not.toHaveBeenCalled()
    expect(click).not.toHaveBeenCalled()
  })
  it('rejects HTML responses instead of saving them as DBML', async () => {
    vi.mocked(apiFetch).mockResolvedValue(
      new Response('<html>sign in</html>', { headers: { 'Content-Type': 'text/html' } }),
    )
    await expect(downloadLogicalModelDbml(7, false, new AbortController().signal)).rejects.toThrow(
      'not a DBML file',
    )
    expect(create).not.toHaveBeenCalled()
  })
  it('does not download when navigation aborts while the body is loading', async () => {
    const controller = new AbortController()
    let resolve!: (blob: Blob) => void
    const response = new Response('', { headers: { 'Content-Type': 'text/plain' } })
    vi.spyOn(response, 'blob').mockReturnValue(
      new Promise((done) => {
        resolve = done
      }),
    )
    vi.mocked(apiFetch).mockResolvedValue(response)
    const pending = downloadLogicalModelDbml(7, false, controller.signal)
    await vi.waitFor(() => expect(response.blob).toHaveBeenCalled())
    controller.abort()
    resolve(new Blob(['Table user { id int }']))
    await expect(pending).rejects.toThrow()
    expect(create).not.toHaveBeenCalled()
    expect(click).not.toHaveBeenCalled()
  })
  it('releases the object URL even if initiating the browser download fails', async () => {
    click.mockImplementation(() => {
      throw new Error('Browser download failed')
    })
    await expect(downloadLogicalModelDbml(7, false, new AbortController().signal)).rejects.toThrow(
      'Browser download failed',
    )
    vi.runOnlyPendingTimers()
    expect(revoke).toHaveBeenCalledWith('blob:dbml')
    expect(document.querySelector('a[download]')).toBeNull()
  })
})
