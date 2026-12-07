import { afterEach, expect, it, vi } from 'vitest'
import { request } from './auth'
import { listMoveAssets, validateAssetMove, moveAssets } from './assetMoves'

vi.mock('./auth', () => ({ request: vi.fn() }))
afterEach(() => vi.clearAllMocks())

it('requests 25 rows and passes the requested page offset and filters to the server', async () => {
  // The maintenance table must fetch a full 25-row page, including later filtered pages.
  const abort = new AbortController()
  await listMoveAssets('Customer', 7, 'schema', 25, abort.signal)
  const [path, method, , , signal] = vi.mocked(request).mock.calls[0]
  const url = new URL(path, 'http://localhost')
  expect(url.pathname).toBe('/source-asset-moves')
  expect(Object.fromEntries(url.searchParams)).toEqual({
    search: 'Customer',
    source_id: '7',
    kind: 'schema',
    offset: '25',
    limit: '25',
  })
  expect(method).toBe('GET')
  expect(signal).toBe(abort.signal)
})

it('validates the reviewed destination before submitting its validation proof', async () => {
  // Validation is a separate read-only decision; the write carries its server-issued receipt.
  const data = { asset_ids: [1], destination_source_system_id: 7, token: 'a'.repeat(64) }
  const abort = new AbortController()
  await validateAssetMove(data, abort.signal)
  expect(request).toHaveBeenLastCalledWith(
    '/source-asset-moves/validate',
    'POST',
    data,
    undefined,
    abort.signal,
  )
  const confirmed = { ...data, validation_token: 'b'.repeat(64) }
  await moveAssets(confirmed)
  expect(request).toHaveBeenLastCalledWith('/source-asset-moves', 'POST', confirmed)
})
