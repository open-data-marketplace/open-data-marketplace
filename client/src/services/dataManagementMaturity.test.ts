import { afterEach, describe, expect, it, vi } from 'vitest'
import { request } from './auth'
import {
  getMaturityOverview,
  getMaturityRecords,
  getMaturityExplanation,
  getGovernanceContext,
  type MaturityOverviewOptions,
  type MaturityRecordsOptions,
} from './dataManagementMaturity'

vi.mock('./auth', () => ({ request: vi.fn() }))

afterEach(() => vi.clearAllMocks())

describe('Data Management Maturity API client', () => {
  it('keeps Source System drill-down filtering on the server', async () => {
    await getMaturityRecords('data_assets_without_effective_data_owner', {
      domainIds: [4],
      domainScope: 'direct',
      population: 'numerator',
      page: 1,
      pageSize: 5,
      sourceSystemIds: [12, 14],
      sourceUnassigned: false,
    })
    expect(vi.mocked(request).mock.calls[0]?.[0]).toContain(
      'source_system_ids=12&source_system_ids=14&source_unassigned=false',
    )
  })
  it('uses bounded offsets and explicit governance sections for evidence continuation', async () => {
    const signal = new AbortController().signal
    await getMaturityExplanation('approved_cdes', 8, 25, 25, signal)
    expect(request).toHaveBeenLastCalledWith(
      '/data-management-maturity/kpis/approved_cdes/records/8/explanation?offset=25&limit=25',
      'GET',
      undefined,
      undefined,
      signal,
    )
    await getGovernanceContext('data_product', 9, ['business_terms'], 10, 10, signal)
    expect(request).toHaveBeenLastCalledWith(
      '/data-management-maturity/entities/data_product/9/context?offset=10&limit=10&sections=business_terms',
      'GET',
      undefined,
      undefined,
      signal,
    )
  })
  it('maps selected domains and bucket options to the overview contract', async () => {
    const options: MaturityOverviewOptions = {
      domainIds: [4, 9],
      domainScope: 'descendants',
      includeEnterpriseShared: true,
      includeUnassigned: false,
    }
    const controller = new AbortController()
    vi.mocked(request).mockResolvedValueOnce({})

    await getMaturityOverview(options, controller.signal)

    expect(request).toHaveBeenCalledWith(
      '/data-management-maturity/overview?domain_ids=4&domain_ids=9&domain_scope=descendants&include_enterprise_shared=true&include_unassigned=false',
      'GET',
      undefined,
      undefined,
      controller.signal,
    )
  })

  it('keeps numerator, selected row, and server pagination in one records request', async () => {
    const options: MaturityRecordsOptions = {
      domainIds: [4],
      domainScope: 'descendants',
      includeEnterpriseShared: false,
      includeUnassigned: false,
      population: 'denominator',
      domainId: 9,
      page: 3,
      pageSize: 25,
    }
    vi.mocked(request).mockResolvedValueOnce({})

    await getMaturityRecords('data_assets_without_description', options)

    expect(request).toHaveBeenCalledWith(
      '/data-management-maturity/kpis/data_assets_without_description/records?domain_ids=4&domain_scope=descendants&include_enterprise_shared=false&include_unassigned=false&population=denominator&page=3&page_size=25&domain_id=9',
      'GET',
      undefined,
      undefined,
      undefined,
    )
  })

  it('narrows special-bucket records without assigning a Data Domain identifier', async () => {
    vi.mocked(request).mockResolvedValueOnce({})

    await getMaturityRecords('approved_cdes', {
      domainIds: [],
      domainScope: 'direct',
      includeEnterpriseShared: true,
      includeUnassigned: false,
      population: 'numerator',
      bucket: 'enterprise_shared',
      page: 1,
      pageSize: 25,
    })

    const path = vi.mocked(request).mock.calls[0]?.[0]
    expect(path).toContain('bucket=enterprise_shared')
    expect(path).not.toContain('domain_id=')
  })
})
