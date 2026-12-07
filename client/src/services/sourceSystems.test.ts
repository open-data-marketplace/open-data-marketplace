import { setAnonymousVisitor } from './accessState'
import { afterEach, describe, expect, it, vi } from 'vitest'
import {
  createSourceSystem,
  checkSourceSystemCode,
  deactivateSourceSystem,
  getSourceSystem,
  getSourceSystemManagementOptions,
  listSourceSystems,
  safeExternalUrl,
  sourceTypeLabel,
  updateSourceSystem,
} from './sourceSystems'
import {
  setSourceConnection,
  setSourceSchedule,
  syncSourceSystem,
  testDraftConnection,
} from './sourceSystems'
import {
  getSourceConnection,
  getSourceSchedule,
  getSourceSyncRun,
  listSourceAssets,
  listSourceContainers,
  listSourceRelationships,
  listSourceSyncRuns,
  testSourceConnection,
} from './sourceSystems'

const respond = (body: unknown) =>
  vi.fn().mockImplementation(async () => new Response(JSON.stringify(body), { status: 200 }))
afterEach(() => vi.unstubAllGlobals())

describe('source system client', () => {
  it('checks exact source codes with the edited source excluded and supports cancellation', async () => {
    // Availability is an authenticated server decision, not a partial catalogue-page lookup.
    const fetchMock = respond({ code: 'unity_local', available: true })
    vi.stubGlobal('fetch', fetchMock)
    const controller = new AbortController()
    await checkSourceSystemCode('unity_local', 42, controller.signal)
    expect(fetchMock.mock.calls[0][0]).toBe(
      '/api/source-systems/code-availability?code=unity_local&system_id=42',
    )
    expect(fetchMock.mock.calls[0][1].signal).toBe(controller.signal)
  })
  it('uses scoped persisted browsing and status endpoints with server-side filters', async () => {
    const fetchMock = respond({ items: [], total: 0 })
    vi.stubGlobal('fetch', fetchMock)
    await listSourceAssets(5, {
      types: ['table', 'view'],
      containerId: 7,
      search: 'order',
      offset: 8,
      limit: 8,
    })
    const params = new URL(fetchMock.mock.calls[0][0], 'http://localhost').searchParams
    expect(params.getAll('asset_type_codes')).toEqual(['table', 'view'])
    expect(params.get('container_id')).toBe('7')
    expect(params.get('offset')).toBe('8')
    expect(params.get('search')).toBe('order')
    await listSourceContainers(5)
    await listSourceRelationships(5, 'contains', 8)
    await listSourceSyncRuns(5, 8)
    await getSourceSyncRun(5, 9)
    await testSourceConnection(5)
    expect(fetchMock.mock.calls.slice(1).map((call) => call[0])).toEqual([
      '/api/source-systems/5/asset-containers',
      '/api/source-systems/5/relationships?search=contains&offset=8&limit=8',
      '/api/source-systems/5/sync-runs?offset=8&limit=8',
      '/api/source-systems/5/sync-runs/9',
      '/api/source-systems/5/connection/test',
    ])
  })
  it('represents absent optional settings explicitly but propagates other read failures', async () => {
    const fetchMock = vi
      .fn()
      .mockResolvedValueOnce(new Response('{"detail":"Not configured"}', { status: 404 }))
      .mockResolvedValueOnce(new Response('{"detail":"Forbidden"}', { status: 403 }))
    vi.stubGlobal('fetch', fetchMock)
    expect(await getSourceConnection(5)).toBeNull()
    await expect(getSourceSchedule(5)).rejects.toThrow('Forbidden')
  })
  it('sends credentials only in intended JSON request bodies and reuses connection/schedule APIs', async () => {
    const fetchMock = respond({})
    vi.stubGlobal('fetch', fetchMock)
    const data = {
      connector_type: 'mysql',
      host: 'db.internal',
      port: 3306,
      username: 'reader',
      password: 'synthetic-only',
    }
    await testDraftConnection(data)
    await setSourceConnection(1, data)
    await setSourceSchedule(1, { interval_minutes: 1440, is_enabled: true })
    await syncSourceSystem(1)
    expect(fetchMock.mock.calls.map((call) => call[0])).toEqual([
      '/api/source-systems/connection/test',
      '/api/source-systems/1/connection',
      '/api/source-systems/1/schedule',
      '/api/source-systems/1/sync',
    ])
    expect(fetchMock.mock.calls.map((call) => call[1].method)).toEqual([
      'POST',
      'PUT',
      'PUT',
      'POST',
    ])
    expect(JSON.parse(fetchMock.mock.calls[0][1].body)).toEqual(data)
  })
  it('reads the dedicated detail response without adding aggregates to list calls', async () => {
    const detail = {
      id: 1,
      connection_configured: true,
      credentials_configured: true,
      connection_health: 'untested',
      latest_sync_run: null,
      asset_counts: { database: 1, schema: 0, table: 2, view: 0, column: 3 },
      relationship_count: 5,
    }
    const fetchMock = respond(detail)
    vi.stubGlobal('fetch', fetchMock)
    expect(await getSourceSystem(1)).toEqual(detail)
    expect(fetchMock.mock.calls[0][0]).toBe('/api/source-systems/1')
  })

  it('serializes list filters', async () => {
    const fetchMock = respond({ items: [], total: 0 })
    vi.stubGlobal('fetch', fetchMock)
    await listSourceSystems({
      search: 'db',
      sourceTypes: ['sql_server', 'oracle'],
      environments: ['prod'],
      active: false,
      limit: 10,
    })
    expect(fetchMock.mock.calls[0][0]).toBe(
      '/api/source-systems?search=db&active=false&limit=10&source_types=sql_server&source_types=oracle&environments=prod',
    )
  })

  it('uses POST, PATCH and DELETE for writes', async () => {
    const fetchMock = respond({})
    vi.stubGlobal('fetch', fetchMock)
    await createSourceSystem({ code: 'a', name: 'A', source_type: 'api' })
    await updateSourceSystem(1, { name: 'B' })
    await deactivateSourceSystem(1)
    expect(fetchMock.mock.calls.map((call) => call[1].method)).toEqual(['POST', 'PATCH', 'DELETE'])
  })

  it('serializes server-side sorting and pagination', async () => {
    const fetchMock = respond({ items: [], total: 0 })
    vi.stubGlobal('fetch', fetchMock)
    await listSourceSystems({ sortBy: 'asset_count', sortDirection: 'desc', offset: 12, limit: 12 })
    const params = new URL(fetchMock.mock.calls[0][0], 'http://localhost').searchParams
    expect(Object.fromEntries(params)).toEqual({
      sort_by: 'asset_count',
      sort_direction: 'desc',
      offset: '12',
      limit: '12',
    })
  })

  it('humanizes unknown source types', () => {
    expect(sourceTypeLabel('sql_server', [{ code: 'sql_server', name: 'SQL Server' }])).toBe(
      'SQL Server',
    )
    expect(sourceTypeLabel('graph_db')).toBe('Graph Db')
  })

  it('only allows http(s) links', () => {
    expect(safeExternalUrl('https://x.test/a')).toBe('https://x.test/a')
    expect(safeExternalUrl('javascript:alert(1)')).toBeNull()
    expect(safeExternalUrl('nope')).toBeNull()
  })
})

// Sharing filters must distinguish a deliberately null association from an omitted criterion.
describe('source-system data-domain filtering', () => {
  it('serializes domain, enterprise and unfiltered reads distinctly', async () => {
    const fetcher = vi
      .fn()
      .mockImplementation(() => Promise.resolve(Response.json({ items: [], total: 0 })))
    vi.stubGlobal('fetch', fetcher)
    await listSourceSystems({ dataDomainId: 8 })
    await listSourceSystems({ dataDomainId: null })
    await listSourceSystems({})
    expect(fetcher.mock.calls.map(([url]) => url)).toEqual([
      '/api/source-systems?data_domain_id=8',
      '/api/source-systems?data_domain_id=null',
      '/api/source-systems?',
    ])
    vi.unstubAllGlobals()
  })
})

it('serializes independent application-domain filters including explicit null', async () => {
  // Omission includes all application contexts; null selects only No Application Domain.
  const fetcher = vi.fn(async (_input: string) => {
    // Return a fresh response for each independent filter request.
    return new Response(JSON.stringify({ items: [], total: 0 }), { status: 200 })
  })
  vi.stubGlobal('fetch', fetcher)
  await listSourceSystems({ applicationDomainId: 9, dataDomainId: 8 })
  expect(fetcher.mock.calls[0]?.[0]).toContain('application_domain_id=9')
  expect(fetcher.mock.calls[0]?.[0]).toContain('data_domain_id=8')
  await listSourceSystems({ applicationDomainId: null })
  expect(fetcher.mock.calls[1]?.[0]).toContain('application_domain_id=null')
  await listSourceSystems()
  expect(fetcher.mock.calls[2]?.[0]).not.toContain('application_domain_id')
})

it('loads eligible source management domains and requests a managed inventory', async () => {
  // Owner branch filtering is requested from the server rather than filtering a paginated catalogue locally.
  const options = {
    can_create: true,
    allow_no_application_domain: false,
    application_domains: [{ id: 9, name: 'Policy Administration' }],
  }
  const fetchMock = respond(options)
  vi.stubGlobal('fetch', fetchMock)
  expect(await getSourceSystemManagementOptions()).toEqual(options)
  await listSourceSystems({ managed: true })
  expect(fetchMock.mock.calls.map((call) => call[0])).toEqual([
    '/api/source-systems/management-options',
    '/api/source-systems?managed=true',
  ])
})

it('uses the public catalogue detail projection without changing source identity reads', async () => {
  // Guest detail pages receive catalogue fields without requesting saved connector settings.
  const fetchMock = respond({})
  vi.stubGlobal('fetch', fetchMock)
  setAnonymousVisitor(true)
  try {
    await getSourceSystem(5, false)
    expect(fetchMock.mock.calls[0][0]).toBe(
      '/api/public/source-systems/5/catalogue-detail?include_relationship_count=false',
    )
  } finally {
    setAnonymousVisitor(false)
  }
})
