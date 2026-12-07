import { afterEach, describe, expect, it, vi } from 'vitest'
import {
  createApplicationDomain,
  getApplicationDomain,
  getApplicationDomainCustodians,
  searchApplicationDomainCustodianCandidates,
  addApplicationDomainCustodian,
  removeApplicationDomainCustodian,
  deleteApplicationDomain,
  listApplicationDomains,
  updateApplicationDomain,
} from './applicationDomains'

const domain = {
  id: 10,
  name: 'Insurance',
  description: 'Insurance software',
  application_domain_owner_id: 1,
  parent_application_domain_id: null,
}

afterEach(() => vi.unstubAllGlobals())

describe('application domain API', () => {
  it('reads every bounded page and uses the administrator endpoint when requested', async () => {
    // Parent choices and overview results must include domains beyond the first API page.
    const fetcher = vi
      .fn()
      .mockResolvedValueOnce(
        Response.json(Array.from({ length: 100 }, (_, id) => ({ ...domain, id }))),
      )
      .mockResolvedValueOnce(Response.json([domain]))
    vi.stubGlobal('fetch', fetcher)
    expect(await listApplicationDomains(true)).toHaveLength(101)
    expect(fetcher.mock.calls.map(([url]) => url)).toEqual([
      '/api/admin/application-domains?offset=0&limit=100',
      '/api/admin/application-domains?offset=100&limit=100',
    ])
  })

  it('writes only the generated application-domain contract and deletes the selected branch', async () => {
    // Application domains never send a representation icon to the server.
    const fetcher = vi.fn().mockImplementation(() => Promise.resolve(Response.json(domain)))
    vi.stubGlobal('fetch', fetcher)
    const data = {
      name: domain.name,
      description: domain.description,
      application_domain_owner_id: 1,
      parent_application_domain_id: null,
    }
    await createApplicationDomain(data)
    await updateApplicationDomain(10, data)
    await deleteApplicationDomain(10)
    expect(fetcher.mock.calls.map(([url, options]) => [url, options.method])).toEqual([
      ['/api/application-domains', 'POST'],
      ['/api/application-domains/10', 'PUT'],
      ['/api/application-domains/10', 'DELETE'],
    ])
    expect(JSON.parse(fetcher.mock.calls[0][1].body)).toEqual(data)
  })
})

// Custody uses its own endpoints and cannot be confused with data-domain stewardship.
describe('application-domain custodian API', () => {
  it('scopes contacts, candidate search and assignments to the selected application domain', async () => {
    // Only the selected user ID is writable; roles and ownership are server-controlled.
    const fetcher = vi.fn().mockImplementation(() => Promise.resolve(Response.json([])))
    vi.stubGlobal('fetch', fetcher)
    await getApplicationDomain(10)
    await getApplicationDomainCustodians(10)
    await searchApplicationDomainCustodianCandidates(10, 'Alex & Sam')
    await addApplicationDomainCustodian(10, 42)
    await removeApplicationDomainCustodian(10, 20)
    expect(fetcher.mock.calls.map(([url, options]) => [url, options.method])).toEqual([
      ['/api/application-domains/10', 'GET'],
      ['/api/application-domains/10/custodians', 'GET'],
      ['/api/application-domains/10/custodians/candidates?search=Alex+%26+Sam', 'GET'],
      ['/api/application-domains/10/custodians', 'POST'],
      ['/api/application-domains/10/custodians/20', 'DELETE'],
    ])
    expect(JSON.parse(fetcher.mock.calls[3][1].body)).toEqual({ user_id: 42 })
  })
  it('keeps Engineer candidate selection and removal explicitly role-scoped', async () => {
    // The shared legacy route distinguishes independent responsibilities for the same user.
    const fetcher = vi.fn().mockImplementation(() => Promise.resolve(Response.json([])))
    vi.stubGlobal('fetch', fetcher)
    await searchApplicationDomainCustodianCandidates(10, 'Alex', undefined, 'data_engineer')
    await addApplicationDomainCustodian(10, 42, 'data_engineer')
    await removeApplicationDomainCustodian(10, 20, 'data_engineer')
    expect(fetcher.mock.calls[0][0]).toBe(
      '/api/application-domains/10/custodians/candidates?search=Alex&role=data_engineer',
    )
    expect(JSON.parse(fetcher.mock.calls[1][1].body)).toEqual({
      user_id: 42,
      role: 'data_engineer',
    })
    expect(fetcher.mock.calls[2][0]).toBe(
      '/api/application-domains/10/custodians/20?role=data_engineer',
    )
  })
})
