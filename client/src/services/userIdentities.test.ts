import { afterEach, expect, it, vi } from 'vitest'
import { getUserIdentities } from './auth'

afterEach(() => vi.unstubAllGlobals())
it('deduplicates referenced IDs and bounds each identity batch to 100 users', async () => {
  // Overview pages request only their referenced identities, without crawling directory pages.
  const fetch = vi.fn(async (input: RequestInfo | URL) => {
    const url = new URL(String(input), 'http://localhost')
    expect(url.pathname).toBe('/api/users/identities')
    return Response.json(url.searchParams.getAll('ids').map((id) => ({ id: Number(id) })))
  })
  vi.stubGlobal('fetch', fetch)
  expect(await getUserIdentities([null, undefined, 0])).toEqual([])
  expect(fetch).not.toHaveBeenCalled()
  const ids = Array.from({ length: 205 }, (_, index) => index + 1)
  const result = await getUserIdentities([...ids, 1, null])
  expect(result.map((person) => person.id)).toEqual(ids)
  expect(fetch).toHaveBeenCalledTimes(3)
  expect(
    fetch.mock.calls.map(
      ([input]) => new URL(String(input), 'http://localhost').searchParams.getAll('ids').length,
    ),
  ).toEqual([100, 100, 5])
})
