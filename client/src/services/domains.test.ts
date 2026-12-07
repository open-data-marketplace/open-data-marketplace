import { afterEach, describe, expect, it, vi } from 'vitest'
import {
  addDomainSteward,
  getDomainStewards,
  listDomains,
  listManagedDomains,
  removeDomainSteward,
  searchDomainStewardCandidates,
} from './domains'

afterEach(() => vi.unstubAllGlobals())

describe('domain client', () => {
  it.each([
    [listDomains, '/api/domains'],
    [listManagedDomains, '/api/admin/domains'],
  ])('paginates the domain directory at %s', async (list, path) => {
    const firstPage = Array.from({ length: 100 }, (_, id) => ({ id, name: `Domain ${id}` }))
    const lastPage = [{ id: 100, name: 'Final domain' }]
    const fetchMock = vi
      .fn()
      .mockResolvedValueOnce(new Response(JSON.stringify(firstPage)))
      .mockResolvedValueOnce(new Response(JSON.stringify(lastPage)))
    vi.stubGlobal('fetch', fetchMock)

    expect(await list()).toEqual([...firstPage, ...lastPage])
    expect(fetchMock.mock.calls.map((call) => call[0])).toEqual([
      `${path}?offset=0&limit=100`,
      `${path}?offset=100&limit=100`,
    ])
  })

  it('keeps steward operations available to domain pages', async () => {
    const fetchMock = vi.fn().mockImplementation(async () => new Response('{}'))
    vi.stubGlobal('fetch', fetchMock)

    await getDomainStewards(3)
    await searchDomainStewardCandidates(3, 'Jane & John')
    await addDomainSteward(3, { user_id: 7, role: 'DATA_STEWARD' })
    await removeDomainSteward(3, 9)

    expect(fetchMock.mock.calls.map((call) => [call[0], call[1].method])).toEqual([
      ['/api/domains/3/stewards', 'GET'],
      ['/api/domains/3/stewards/candidates?search=Jane%20%26%20John', 'GET'],
      ['/api/domains/3/stewards', 'POST'],
      ['/api/domains/3/stewards/9', 'DELETE'],
    ])
  })

  it('preserves the root-only scope across domain directory pages', async () => {
    const fetchMock = vi
      .fn()
      .mockResolvedValueOnce(
        new Response(
          JSON.stringify(Array.from({ length: 100 }, (_, id) => ({ id, parent_domain_id: null }))),
        ),
      )
      .mockResolvedValueOnce(new Response('[]'))
    vi.stubGlobal('fetch', fetchMock)
    await listDomains({ rootOnly: true })
    expect(fetchMock.mock.calls.map(([url]) => url)).toEqual([
      '/api/domains?offset=0&limit=100&root_only=true',
      '/api/domains?offset=100&limit=100&root_only=true',
    ])
  })
})
