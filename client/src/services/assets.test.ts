import { afterEach, describe, expect, it, vi } from 'vitest'
import {
  listAssetAttributeTypes,
  removeAssetAttribute,
  setAssetAttribute,
  updateAssetAttributes,
  deleteAssetRelationship,
  getAsset,
  listAssetRelationships,
  listChildAssets,
  archiveAsset,
  listAssets,
  updateAsset,
  createAssetRelationshipType,
  getAssetForEdit,
  updateAssetBusinessMetadata,
} from './assets'

const respond = (body: unknown) =>
  vi.fn().mockImplementation(async () => new Response(JSON.stringify(body), { status: 200 }))
afterEach(() => vi.unstubAllGlobals())

describe('asset client', () => {
  it('uses the business metadata edit API contracts', async () => {
    const fetchMock = respond({
      id: 5,
      description: 'Updated definition',
      owner: null,
      updated_at: '2026-10-19T12:00:00Z',
    })
    vi.stubGlobal('fetch', fetchMock)

    await getAssetForEdit(5)
    await updateAssetBusinessMetadata(5, {
      description: 'Updated definition',
      data_owner_id: null,
    })

    expect(fetchMock.mock.calls.map((call) => call[0])).toEqual([
      '/api/data-assets/5/edit',
      '/api/data-assets/5',
    ])
    expect(fetchMock.mock.calls[0][1]).toMatchObject({ method: 'GET' })
    expect(fetchMock.mock.calls[1][1]).toMatchObject({
      method: 'PATCH',
      body: '{"description":"Updated definition","data_owner_id":null}',
    })
  })

  it('serializes list filters as repeated query parameters', async () => {
    const fetchMock = respond({ items: [], total: 0 })
    vi.stubGlobal('fetch', fetchMock)
    await listAssets({
      search: 'ord',
      assetTypeIds: [1, 2],
      statuses: ['active'],
      origins: ['discovered'],
      sourceSystemIds: [7],
      limit: 10,
    })
    expect(fetchMock.mock.calls[0][0]).toBe(
      '/api/assets?search=ord&limit=10&asset_type_ids=1&asset_type_ids=2&statuses=active&origins=discovered&source_system_ids=7',
    )
  })

  it('sends partial updates with PATCH and archives with DELETE', async () => {
    const fetchMock = respond({})
    vi.stubGlobal('fetch', fetchMock)
    await updateAsset(5, { description: null })
    await archiveAsset(5)
    expect(fetchMock.mock.calls[0][1]).toMatchObject({
      method: 'PATCH',
      body: '{"description":null}',
    })
    expect(fetchMock.mock.calls[1][1]).toMatchObject({ method: 'DELETE' })
  })

  it('requests relationships, parents and children with filters', async () => {
    const fetchMock = respond({ items: [], total: 0 })
    vi.stubGlobal('fetch', fetchMock)
    await getAsset(5, true)
    await listAssetRelationships(5, { direction: 'incoming', relationshipTypeIds: [3] })
    await listChildAssets(5, { limit: 10 })
    await deleteAssetRelationship(9)
    const urls = fetchMock.mock.calls.map((call) => call[0])
    expect(urls).toEqual([
      '/api/assets/5?include_relationships=true',
      '/api/assets/5/relationships?direction=incoming&relationship_type_ids=3',
      '/api/assets/5/children?limit=10',
      '/api/asset-relationships/9',
    ])
    expect(fetchMock.mock.calls[3][1]).toMatchObject({ method: 'DELETE' })
  })

  it('reads definitions and sets, bulk-updates and removes attribute values', async () => {
    const fetchMock = respond({ items: [], missing_required_codes: [] })
    vi.stubGlobal('fetch', fetchMock)
    await listAssetAttributeTypes(2, true)
    await setAssetAttribute(5, 'data_type', 'int')
    await updateAssetAttributes(5, { nullable: null })
    await removeAssetAttribute(5, 'a b')
    const calls = fetchMock.mock.calls
    expect(calls.map((call) => call[0])).toEqual([
      '/api/asset-types/2/attribute-types?include_inactive=true',
      '/api/assets/5/attributes/data_type',
      '/api/assets/5/attributes',
      '/api/assets/5/attributes/a%20b',
    ])
    expect(calls[1][1]).toMatchObject({ method: 'PUT', body: '{"value":"int"}' })
    expect(calls[2][1]).toMatchObject({ method: 'PATCH', body: '{"values":{"nullable":null}}' })
    expect(calls[3][1]).toMatchObject({ method: 'DELETE' })
  })

  it('requests a filtered, bounded catalog containment inventory', async () => {
    const fetchMock = respond({ items: [], total: 0 })
    vi.stubGlobal('fetch', fetchMock)
    await listAssetRelationships(5, {
      direction: 'outgoing',
      relationshipTypeCode: 'contains',
      targetAssetTypeCodes: ['database', 'schema'],
      offset: 10,
      limit: 10,
    })
    const url = new URL(fetchMock.mock.calls[0][0], 'http://localhost')
    expect(url.searchParams.get('relationship_type_code')).toBe('contains')
    expect(url.searchParams.getAll('target_asset_type_codes')).toEqual(['database', 'schema'])
    expect(url.searchParams.get('offset')).toBe('10')
    expect(url.searchParams.get('limit')).toBe('10')
  })

  it('sends multiple allowed asset type pairs on a relationship type', async () => {
    const fetchMock = respond({})
    vi.stubGlobal('fetch', fetchMock)
    const constraints = [
      { source_asset_type_id: 1, target_asset_type_id: 2 },
      { source_asset_type_id: 2, target_asset_type_id: 4 },
    ]
    await createAssetRelationshipType({ code: 'contains', name: 'Contains', constraints })
    expect(JSON.parse(fetchMock.mock.calls[0][1].body).constraints).toEqual(constraints)
  })
})
