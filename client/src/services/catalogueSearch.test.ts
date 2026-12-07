import { afterEach, expect, it, vi } from 'vitest'
import { searchMarketplace, searchScopedSuggestions } from './catalogueSearch'

afterEach(() => vi.unstubAllGlobals())

it('keeps governance and application IDs separate in results and suggestion requests', async () => {
  // Reusing a numeric identity across domain families must never substitute one filter for the other.
  const fetch = vi
    .fn()
    .mockImplementation(() =>
      Promise.resolve(new Response(JSON.stringify({ results: [] }), { status: 200 })),
    )
  vi.stubGlobal('fetch', fetch)
  await searchMarketplace({
    query: 'customer',
    entityType: 'logical_attribute',
    domainIds: [7],
    applicationDomainIds: [7, 9],
  })
  await searchScopedSuggestions('customer', 'logical_attribute', undefined, {
    domainIds: [7],
    applicationDomainIds: [7, 9],
  })
  for (const [input] of fetch.mock.calls) {
    const params = new URL(String(input), window.location.origin).searchParams
    expect(params.getAll('domain_ids')).toEqual(['7'])
    expect(params.getAll('application_domain_ids')).toEqual(['7', '9'])
  }
})

it('delivers Asset rows before receiving counts and facets on the same request', async () => {
  // Hold the summary record back to prove the caller can render before it arrives.
  const encoder = new TextEncoder()
  let stream!: ReadableStreamDefaultController<Uint8Array>
  const cancel = vi.fn()
  const body = new ReadableStream<Uint8Array>({
    start(controller) {
      stream = controller
    },
    cancel,
  })
  const fetch = vi
    .fn()
    .mockResolvedValue(new Response(body, { headers: { 'Content-Type': 'application/x-ndjson' } }))
  vi.stubGlobal('fetch', fetch)
  const page = { query: 'customer', results: [] }
  const summary = { total: 0, counts: {}, facets: {} }
  const onPage = vi.fn()
  const search = searchMarketplace({ query: 'customer', entityType: 'data_asset' }, onPage)
  stream.enqueue(encoder.encode('{"query":"customer",'))
  stream.enqueue(encoder.encode('"results":[]}\n'))
  await vi.waitFor(() => expect(onPage).toHaveBeenCalledWith(page))
  stream.enqueue(encoder.encode(JSON.stringify(summary) + '\n'))
  stream.close()
  await expect(search).resolves.toEqual({ ...page, ...summary })
  expect(fetch).toHaveBeenCalledTimes(1)
  expect(cancel).not.toHaveBeenCalled()
})
