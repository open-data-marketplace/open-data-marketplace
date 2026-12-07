import { beforeEach, describe, expect, it, vi } from 'vitest'
import { request } from './auth'
import {
  getAssetQualityChecks,
  getAssetQualityExecutions,
  getAssetQualityTrend,
  getCheckTrends,
} from './dataQuality'

vi.mock('./auth', () => ({ request: vi.fn() }))
beforeEach(() => vi.mocked(request).mockReset())

describe('Asset quality scope contracts', () => {
  it('preserves direct scope for existing Check, history and execution callers', () => {
    void getAssetQualityChecks(6, { offset: 0 })
    void getAssetQualityTrend(6, 90)
    void getAssetQualityExecutions(6, 5)
    const paths = vi.mocked(request).mock.calls.map((call) => call[0])
    expect(paths).toEqual([
      '/data-quality/checks?asset_id=6&status=active&offset=0&limit=10',
      '/data-quality/trend?asset_id=6&days=90',
      '/data-quality/executions?asset_id=6&offset=5&limit=5',
    ])
  })
  it('requests physical containment and server-side filters explicitly for Tables', () => {
    void getAssetQualityChecks(5, {
      includeDescendants: true,
      checkLevel: 'column',
      checkType: 'freshness',
      severity: 'high',
      offset: 0,
    })
    const params = new URL(vi.mocked(request).mock.calls[0][0], 'http://localhost').searchParams
    expect(Object.fromEntries(params)).toMatchObject({
      asset_id: '5',
      include_descendants: 'true',
      check_level: 'column',
      check_type: 'freshness',
      severity: 'high',
    })
    void getAssetQualityTrend(5, 30, true)
    void getAssetQualityExecutions(5, 0, true)
    expect(
      vi
        .mocked(request)
        .mock.calls.slice(1)
        .map((call) => call[0]),
    ).toEqual([
      '/data-quality/trend?asset_id=5&days=30&include_descendants=true',
      '/data-quality/executions?asset_id=5&offset=0&limit=5&include_descendants=true',
    ])
  })
  it('batches bounded individual histories without altering the default daily trend contract', () => {
    void getCheckTrends([1, 2], 90, 8)
    void getCheckTrends([1], 30)
    expect(vi.mocked(request).mock.calls.map((call) => call[0])).toEqual([
      '/data-quality/checks/trends?days=90&check_ids=1&check_ids=2&recent_limit=8',
      '/data-quality/checks/trends?days=30&check_ids=1',
    ])
  })
})
