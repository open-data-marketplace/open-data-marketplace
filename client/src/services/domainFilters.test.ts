import { beforeEach, expect, it, vi } from 'vitest'
import { request } from './auth'
import {
  getDataQualityOverview,
  getDataQualityTrend,
  getQualityChecks,
  getQualityDatasets,
} from './dataQuality'
import { listBusinessRules } from './businessRules'
import { listLogicalDataModels } from './logicalDataModels'
import { listDataUseContracts } from './dataUseContracts'

vi.mock('./auth', () => ({ request: vi.fn() }))
beforeEach(() => vi.clearAllMocks())

it('serializes multi-domain quality scope identically for inventory, summaries and trends', async () => {
  // Repeated IDs must reach PostgreSQL as an OR scope rather than one comma-separated value.
  for (const read of [
    getDataQualityOverview,
    getDataQualityTrend,
    getQualityChecks,
    getQualityDatasets,
  ]) {
    await read({ dataDomainIds: [7, 9] })
    const url = new URL(String(vi.mocked(request).mock.calls.slice(-1)[0][0]), 'http://localhost')
    expect(url.searchParams.getAll('data_domain_ids')).toEqual(['7', '9'])
    expect(url.searchParams.has('data_domain_id')).toBe(false)
  }
})

it('preserves exact Domain IDs and Unassigned across Rule, Model and Contract query contracts', async () => {
  // Each catalogue keeps its existing query vocabulary while accepting several independent choices.
  await listBusinessRules({ data_domain_ids: [7, 9] })
  await listLogicalDataModels({ domains: ['7', 'unassigned'] })
  await listDataUseContracts(
    {
      search: '',
      status: null,
      useCaseId: null,
      domainId: null,
      domainIds: [7, 9],
      page: 1,
      pageSize: 25,
      sortBy: 'last_activity_at',
      sortDirection: 'desc',
    },
    false,
  )
  const queries = vi
    .mocked(request)
    .mock.calls.map(([url]) => new URL(String(url), 'http://localhost').searchParams)
  expect(queries[0].getAll('data_domain_ids')).toEqual(['7', '9'])
  expect(queries[1].getAll('domains')).toEqual(['7', 'unassigned'])
  expect(queries[2].getAll('domain_ids')).toEqual(['7', '9'])
})
