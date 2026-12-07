import { beforeEach, afterEach, describe, expect, it, vi } from 'vitest'
import { setAnonymousVisitor } from './accessState'
import {
  favoriteIds,
  favoritePending,
  favoritesReadError,
  refreshFavorites,
  setDataProductFavorite,
  setFavoritesAccount,
} from './dataProductActions'

beforeEach(() => {
  // Independent account sessions start without another test's personal cache.
  setAnonymousVisitor(false)
  setFavoritesAccount(null)
  setFavoritesAccount(7)
})
afterEach(() => {
  vi.unstubAllGlobals()
  setFavoritesAccount(null)
})

function deferred<T>() {
  // Controlled network ordering exercises double-click and account-switch races without timers.
  let resolve!: (value: T) => void
  const promise = new Promise<T>((accept) => {
    resolve = accept
  })
  return { promise, resolve }
}

describe('shared account-owned favorites', () => {
  it('confirms persistence before changing state and deduplicates concurrent clicks', async () => {
    // Pending is visible while the authoritative write is outstanding; a duplicate click submits once.
    const network = deferred<Response>()
    const fetch = vi.fn(() => network.promise)
    vi.stubGlobal('fetch', fetch)
    const first = setDataProductFavorite(30, true),
      duplicate = setDataProductFavorite(30, true)
    expect(favoritePending.value.has(30)).toBe(true)
    expect(favoriteIds.value).toEqual([])
    expect(fetch).toHaveBeenCalledTimes(1)
    network.resolve(new Response(null, { status: 204 }))
    await Promise.all([first, duplicate])
    expect(favoriteIds.value).toEqual([30])
    expect(favoritePending.value.has(30)).toBe(false)
    vi.stubGlobal(
      'fetch',
      vi.fn(async () => new Response(null, { status: 204 })),
    )
    await setDataProductFavorite(30, false)
    expect(favoriteIds.value).toEqual([])
  })
  it('never reports a failed save or failed removal as success', async () => {
    // A pessimistic update needs no guessed rollback: the last acknowledged state remains intact.
    vi.stubGlobal(
      'fetch',
      vi.fn(async () => Response.json([30])),
    )
    await refreshFavorites()
    vi.stubGlobal(
      'fetch',
      vi.fn(async () => Response.json({ detail: 'Unavailable' }, { status: 503 })),
    )
    await expect(setDataProductFavorite(31, true)).rejects.toThrow()
    await expect(setDataProductFavorite(30, false)).rejects.toThrow()
    expect(favoriteIds.value).toEqual([30])
    expect(favoritePending.value.size).toBe(0)
  })
  it('distinguishes failed reads from an empty collection and supports retry', async () => {
    // Existing IDs are retained for recovery, while the UI receives a separate error state.
    vi.stubGlobal(
      'fetch',
      vi.fn(async () => Response.json([30])),
    )
    await refreshFavorites()
    vi.stubGlobal(
      'fetch',
      vi.fn(async () => new Response(null, { status: 503 })),
    )
    await expect(refreshFavorites()).rejects.toThrow()
    expect(favoritesReadError.value).toContain('could not be loaded')
    expect(favoriteIds.value).toEqual([30])
    vi.stubGlobal(
      'fetch',
      vi.fn(async () => Response.json([])),
    )
    await refreshFavorites()
    expect(favoritesReadError.value).toBe('')
    expect(favoriteIds.value).toEqual([])
  })
  it('does not apply an older refresh over a completed save', async () => {
    // A slow GET started before a PUT must not erase the confirmed new bookmark.
    const get = deferred<Response>()
    vi.stubGlobal(
      'fetch',
      vi.fn((_url, init) =>
        init?.method === 'PUT' ? Promise.resolve(new Response(null, { status: 204 })) : get.promise,
      ),
    )
    const refresh = refreshFavorites()
    await setDataProductFavorite(30, true)
    get.resolve(Response.json([]))
    await refresh
    expect(favoriteIds.value).toEqual([30])
  })
  it('invalidates delayed reads and writes on account change', async () => {
    // A response for the previous user cannot populate the next user's Saved page.
    const network = deferred<Response>()
    vi.stubGlobal(
      'fetch',
      vi.fn(() => network.promise),
    )
    const write = setDataProductFavorite(30, true)
    setFavoritesAccount(8)
    network.resolve(new Response(null, { status: 204 }))
    await write
    expect(favoriteIds.value).toEqual([])
    expect(favoritePending.value.size).toBe(0)
  })
})
