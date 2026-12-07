import { beforeEach, describe, expect, it, vi } from 'vitest'
import { request } from './auth'
import { getQualityDatasets, getQualityDatasetOwners } from './dataQuality'

vi.mock('./auth', () => ({ request: vi.fn() }))
beforeEach(() => vi.mocked(request).mockReset())

describe('Dataset inventory API contracts', () => {
  it('sends the table-level scope and pagination to the quality API', () => {
    void getQualityDatasets({
      search: 'bank.customers',
      qualityStatus: 'critical',
      dataDomainId: 7,
      sourceSystemId: 12,
      ownerId: 4,
      sortBy: 'last_scan_at',
      sortDirection: 'desc',
      offset: 10,
      limit: 10,
    })
    expect(request).toHaveBeenCalledExactlyOnceWith(
      '/data-quality/datasets?search=bank.customers&quality_status=critical&data_domain_id=7&source_system_id=12&owner_id=4&sort_by=last_scan_at&sort_direction=desc&offset=10&limit=10',
      'GET',
    )
  })

  it('bounds owner search and forwards cancellation without exposing user email or authority', () => {
    const controller = new AbortController()
    void getQualityDatasetOwners('Diego', 4, controller.signal)
    expect(request).toHaveBeenCalledExactlyOnceWith(
      '/data-quality/datasets/owners?search=Diego&limit=25&owner_id=4',
      'GET',
      undefined,
      undefined,
      controller.signal,
    )
  })
})
