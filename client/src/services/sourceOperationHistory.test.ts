import { afterEach, describe, expect, it, vi } from 'vitest'
import { apiFetch, request } from './auth'
import {
  exportOperationHistory,
  historyParameters,
  listOperationHistory,
  getScopeReport,
  exportScopeReport,
} from './sourceOperationHistory'
vi.mock('./auth', () => ({
  apiFetch: vi.fn(),
  request: vi.fn(),
  ApiError: class extends Error {
    constructor(
      message: string,
      readonly status: number,
    ) {
      super(message)
    }
  },
}))
afterEach(() => {
  vi.restoreAllMocks()
  vi.unstubAllGlobals()
})
describe('source operation history contracts', () => {
  it('encodes filters without losing zeros and binds operation IDs to their source', async () => {
    expect(historyParameters({ search: '#108', requested_by_id: 0, status: null }).toString()).toBe(
      'search=%23108&requested_by_id=0',
    )
    await listOperationHistory(42, { operation: 'catalog_listing' })
    expect(request).toHaveBeenCalledWith(
      '/source-systems/42/scan-history?operation=catalog_listing',
      'GET',
      undefined,
      undefined,
      undefined,
    )
  })
  it('exports every matching page with a single header and a bounded request time', async () => {
    vi.mocked(apiFetch)
      .mockResolvedValueOnce(
        new Response('id,status\n1,succeeded\n', { headers: { 'X-Total-Count': '1001' } }),
      )
      .mockResolvedValueOnce(
        new Response('id,status\n2,failed\n', { headers: { 'X-Total-Count': '1001' } }),
      )
    let blob: Blob | undefined
    vi.stubGlobal(
      'URL',
      class extends URL {
        static createObjectURL(value: Blob) {
          blob = value
          return 'blob:fixture'
        }
        static revokeObjectURL() {}
      },
    )
    vi.spyOn(HTMLAnchorElement.prototype, 'click').mockImplementation(() => {})
    await exportOperationHistory(42, { origin: 'api' })
    expect(apiFetch).toHaveBeenCalledTimes(2)
    expect(String(vi.mocked(apiFetch).mock.calls[1]?.[0])).toContain('offset=1000')
    expect(String(vi.mocked(apiFetch).mock.calls[1]?.[0])).toContain('until=')
    expect(await blob?.text()).toBe('id,status\n1,succeeded\n2,failed\n')
  })
  it('fails explicitly when export metadata is unavailable', async () => {
    vi.mocked(apiFetch).mockResolvedValue(new Response('id,status\n'))
    await expect(exportOperationHistory(42, {})).rejects.toThrow('size is unavailable')
  })
  it('exports the complete filtered scope selection without child or page bounds', async () => {
    const create = vi.fn(() => 'blob:scopes')
    vi.stubGlobal(
      'URL',
      class extends URL {
        static createObjectURL = create
        static revokeObjectURL() {}
      },
    )
    vi.spyOn(HTMLAnchorElement.prototype, 'click').mockImplementation(() => {})
    vi.mocked(apiFetch).mockResolvedValue(new Response('name\n"é"\n'))
    await exportScopeReport(42, 108, {
      search: 'bank',
      status: 'completed',
      changes_only: true,
      offset: 25,
      limit: 25,
      parent_scope_id: 'context',
    })
    const path = String(vi.mocked(apiFetch).mock.lastCall?.[0])
    expect(path).toContain('/42/scan-history/108/scopes/export?')
    expect(path).toContain('search=bank&status=completed&changes_only=true')
    expect(path).not.toMatch(/offset|limit|parent_scope_id/)
    expect(create).toHaveBeenCalledOnce()
    await getScopeReport(42, 108, { parent_scope_id: 'catalog/a', offset: 25 })
    expect(request).toHaveBeenLastCalledWith(
      '/source-systems/42/scan-history/108/scopes?parent_scope_id=catalog%2Fa&offset=25',
      'GET',
      undefined,
      undefined,
      undefined,
    )
    vi.mocked(apiFetch).mockResolvedValue(new Response('', { status: 403 }))
    await expect(exportScopeReport(42, 108, {})).rejects.toThrow('Scope export failed')
  })
})
