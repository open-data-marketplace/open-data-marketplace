import { afterEach, describe, expect, it, vi } from 'vitest'
const { getEffectiveCapabilitiesForDomains } =
  await vi.importActual<typeof import('./authorization')>('./authorization')
afterEach(() => vi.unstubAllGlobals())
describe('domain capability batches', () => {
  it('deduplicates IDs and sends sequential batches of at most 100 domains', async () => {
    // Large editor directories must not create one request per domain or unbounded concurrency.
    const calls: URL[] = []
    let active = 0
    let peak = 0
    vi.stubGlobal(
      'fetch',
      vi.fn(async (input: RequestInfo | URL) => {
        active++
        peak = Math.max(peak, active)
        const url = new URL(String(input), 'http://localhost')
        calls.push(url)
        await Promise.resolve()
        active--
        return Response.json({
          resource_type: 'data_product',
          items: url.searchParams.getAll('domain_ids').map((id) => ({
            resource_id: Number(id),
            capabilities: { resource_type: 'data_product', create: true },
          })),
        })
      }),
    )
    const ids = Array.from({ length: 250 }, (_, index) => index + 1)
    const result = await getEffectiveCapabilitiesForDomains('data_product', [...ids, 1, 2])
    expect(calls.map((url) => url.searchParams.getAll('domain_ids').length)).toEqual([100, 100, 50])
    expect(calls.every((url) => url.pathname === '/api/authorization/capabilities/domains')).toBe(
      true,
    )
    expect(peak).toBe(1)
    expect(result.items.map((item) => item.resource_id)).toEqual(ids)
  })
  it('does not request empty batches and stops on failure', async () => {
    // A failed policy check must reject the editor load rather than return partial permission data.
    const fetch = vi.fn(async () => Response.json({ detail: 'Unavailable' }, { status: 503 }))
    vi.stubGlobal('fetch', fetch)
    expect((await getEffectiveCapabilitiesForDomains('glossary', [])).items).toEqual([])
    expect(fetch).not.toHaveBeenCalled()
    await expect(
      getEffectiveCapabilitiesForDomains(
        'glossary',
        Array.from({ length: 101 }, (_, index) => index + 1),
      ),
    ).rejects.toThrow('Unavailable')
    expect(fetch).toHaveBeenCalledTimes(1)
  })
})

it('requests source-specific creation and resource-specific asset capabilities without caching', async () => {
  // Changing the selected Source System must produce a fresh authoritative capability request.
  const { getEffectiveCapabilities } =
    await vi.importActual<typeof import('./authorization')>('./authorization')
  const fetcher = vi.fn(async (_input: RequestInfo | URL) =>
    Response.json({ resource_type: 'data_asset', create: false, edit: false }),
  )
  vi.stubGlobal('fetch', fetcher)
  await getEffectiveCapabilities('data_asset', { sourceSystemId: 10 })
  await getEffectiveCapabilities('data_asset', { sourceSystemId: 11 })
  await getEffectiveCapabilities('data_asset', { resourceId: 5 })
  expect(fetcher.mock.calls.map(([url]) => String(url))).toEqual([
    '/api/authorization/capabilities?resource_type=data_asset&source_system_id=10',
    '/api/authorization/capabilities?resource_type=data_asset&source_system_id=11',
    '/api/authorization/capabilities?resource_type=data_asset&resource_id=5',
  ])
})
