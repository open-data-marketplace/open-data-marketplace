import { afterEach, describe, expect, it, vi } from 'vitest'
import { findAssetRelationshipType } from './assetRelationshipTypes'
afterEach(() => vi.unstubAllGlobals())
describe('relationship metamodel lookup', () => {
  it('resolves containment across catalogue pages without a fixed ID', async () => {
    // Column inspectors must paginate containment, independently of a view's Data Flow edges.
    const first = {
      items: Array.from({ length: 100 }, (_, id) => ({ id: id + 1, code: `custom_${id}` })),
      total: 101,
    }
    const second = { items: [{ id: 113, code: 'contains' }], total: 101 }
    const fetchMock = vi
      .fn()
      .mockResolvedValueOnce(new Response(JSON.stringify(first), { status: 200 }))
      .mockResolvedValueOnce(new Response(JSON.stringify(second), { status: 200 }))
    vi.stubGlobal('fetch', fetchMock)
    expect((await findAssetRelationshipType('contains'))?.id).toBe(113)
    expect(fetchMock.mock.calls.map((call) => call[0])).toEqual([
      '/api/asset-relationship-types?include_inactive=true&search=contains&active=true&offset=0&limit=100',
      '/api/asset-relationship-types?include_inactive=true&search=contains&active=true&offset=100&limit=100',
    ])
  })
})
