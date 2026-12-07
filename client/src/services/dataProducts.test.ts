import { afterEach, expect, it, vi } from 'vitest'
import { queryDataProducts } from './dataProducts'
afterEach(() => vi.unstubAllGlobals())
it('sends bounded product queries with all active filters and cancellation', async () => {
  // Product discovery never loops through the catalogue behind a single service call.
  const fetch = vi.fn(async () =>
    Response.json({
      items: [],
      total: 0,
      catalogue_total: 0,
      facets: { domains: [], statuses: {}, types: {}, certifications: {} },
      quality_counts: { green: 0, amber: 0, red: 0, unknown: 0 },
    }),
  )
  vi.stubGlobal('fetch', fetch)
  const controller = new AbortController()
  await queryDataProducts({
    search: '100% & risk',
    sort: 'updated',
    offset: 40,
    limit: 20,
    domainIds: ['7', '9'],
    statuses: ['published', 'design'],
    types: ['subject-oriented'],
    certifications: ['true', 'false'],
    qualityStatuses: ['amber', 'red'],
    publicationMethods: ['programmatic'],
    classifications: ['CONFIDENTIAL'],
    versionScope: 'latest_published',
    grouped: true,
    mine: true,
    signal: controller.signal,
  })
  expect(fetch).toHaveBeenCalledTimes(1)
  const [path, options] = vi.mocked(globalThis.fetch).mock.calls[0]
  const params = new URL(String(path), 'http://localhost').searchParams
  expect(params.get('search')).toBe('100% & risk')
  expect(params.getAll('domain_ids')).toEqual(['7', '9'])
  expect(params.getAll('statuses')).toEqual(['published', 'design'])
  expect(params.getAll('certifications')).toEqual(['true', 'false'])
  expect(params.getAll('quality_statuses')).toEqual(['amber', 'red'])
  expect(params.get('offset')).toBe('40')
  expect(params.get('limit')).toBe('20')
  expect(params.get('mine')).toBe('true')
  expect(params.getAll('publication_methods')).toEqual(['programmatic'])
  expect(params.getAll('classifications')).toEqual(['CONFIDENTIAL'])
  expect(params.get('version_scope')).toBe('latest_published')
  expect(params.get('grouped')).toBe('true')
  expect(options?.signal).toBe(controller.signal)
})
