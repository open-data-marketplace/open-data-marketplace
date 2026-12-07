import { afterEach, describe, expect, it, vi } from 'vitest'
import {
  listBusinessTerms,
  listBusinessTermsForGlossary,
  searchBusinessTermParents,
} from './businessTerms'

afterEach(() => vi.unstubAllGlobals())

describe('Business Term listing filters', () => {
  it('uses the scoped paginated compact search contract for parent candidates', async () => {
    const fetch = vi.fn().mockResolvedValue(new Response(JSON.stringify([])))
    vi.stubGlobal('fetch', fetch)

    await searchBusinessTermParents(20, ' customer ', 30)

    expect(fetch.mock.calls[0]?.[0]).toBe(
      '/api/business-terms?glossary_id=20&q=customer&archived=false&compact=true&offset=0&limit=20&exclude_id=30',
    )
  })

  it('sends each selected Tag ID alongside the existing active-term pagination', async () => {
    const fetch = vi.fn().mockResolvedValue(new Response(JSON.stringify([])))
    vi.stubGlobal('fetch', fetch)

    await listBusinessTerms({ tagIds: [7, 9] })

    expect(fetch.mock.calls[0]?.[0]).toBe(
      '/api/business-terms?archived=false&offset=0&limit=100&tag_ids=7&tag_ids=9',
    )
  })

  it('preserves all matching tagged terms across pages', async () => {
    const firstPage = Array.from({ length: 100 }, (_, id) => ({ id }))
    const fetch = vi
      .fn()
      .mockResolvedValueOnce(new Response(JSON.stringify(firstPage)))
      .mockResolvedValueOnce(new Response(JSON.stringify([{ id: 100 }])))
    vi.stubGlobal('fetch', fetch)

    expect(await listBusinessTerms({ tagIds: [7] })).toHaveLength(101)
    expect(fetch.mock.calls[1]?.[0]).toBe(
      '/api/business-terms?archived=false&offset=100&limit=100&tag_ids=7',
    )
  })
})

it.each(['all', 'glossary'])('cancels the %s term drain between pages', async (scope) => {
  // An abandoned first page must never schedule the remaining catalogue reads.
  const controller = new AbortController()
  const fetch = vi.fn().mockImplementation(async () => {
    controller.abort()
    return new Response(JSON.stringify(Array.from({ length: 100 }, (_, id) => ({ id }))))
  })
  vi.stubGlobal('fetch', fetch)
  const request =
    scope === 'all'
      ? listBusinessTerms({}, controller.signal)
      : listBusinessTermsForGlossary(1, controller.signal)
  await expect(request).rejects.toThrow()
  expect(fetch).toHaveBeenCalledTimes(1)
})
