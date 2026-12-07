import { afterEach, describe, expect, it, vi } from 'vitest'
const { getEntityTags, listTags, saveEntityTags, slugFromName } =
  await vi.importActual<typeof import('./tags')>('./tags')

// Service checks exercise the real CSRF-aware request layer and generated contracts.
afterEach(() => vi.unstubAllGlobals())
describe('shared Tag API', () => {
  it('loads every assigned page', async () => {
    const first = Array.from({ length: 100 }, (_, id) => ({ id }))
    const fetch = vi
      .fn()
      .mockResolvedValueOnce(new Response(JSON.stringify({ items: first, total: 101 })))
      .mockResolvedValueOnce(new Response(JSON.stringify({ items: [{ id: 100 }], total: 101 })))
    vi.stubGlobal('fetch', fetch)
    expect(await getEntityTags('data_asset', 42)).toHaveLength(101)
    expect(fetch.mock.calls[1]?.[0]).toBe('/api/tags/entities/data_asset/42?offset=100&limit=100')
  })
  it('sends one atomic reviewed selection and keeps conflict details', async () => {
    const fetch = vi
      .fn()
      .mockResolvedValue(
        new Response(JSON.stringify({ detail: 'Tags changed. Reload.' }), { status: 409 }),
      )
    vi.stubGlobal('fetch', fetch)
    await expect(saveEntityTags('use_case', 8, [2, 3], [1, 2])).rejects.toThrow(
      'Tags changed. Reload.',
    )
    const init = fetch.mock.calls[0]?.[1] as RequestInit
    expect(init.method).toBe('PATCH')
    expect(JSON.parse(init.body as string)).toEqual({ tag_ids: [2, 3], expected_tag_ids: [1, 2] })
    expect(init.headers).toMatchObject({ 'X-Marketplace-CSRF': '1' })
  })
  it('encodes server-side global search and pagination', async () => {
    const fetch = vi.fn().mockResolvedValue(new Response(JSON.stringify({ items: [], total: 0 })))
    vi.stubGlobal('fetch', fetch)
    await listTags({ search: 'Customer & GDPR', isActive: true, offset: 6, limit: 6 })
    expect(fetch.mock.calls[0]?.[0]).toBe(
      '/api/tags?offset=6&limit=6&search=Customer+%26+GDPR&is_active=true',
    )
  })
  it('creates a stable valid slug from the business name', () => {
    expect(slugFromName(' GDPR & Customer Data ')).toBe('gdpr-customer-data')
    expect(slugFromName('Café')).toBe('cafe')
    expect(slugFromName('日本')).toMatch(/^tag-/)
  })
})
