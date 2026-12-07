import type { DataQualityAssetAggregate } from '../../services/dataQuality'

// Shared, contract-shaped evidence keeps sidebar and detail regression fixtures consistent.
export function aggregateFixture(
  overrides: Partial<DataQualityAssetAggregate> = {},
): DataQualityAssetAggregate {
  const direct = {
    score: '90.00',
    coverage: '100.00',
    rag_status: 'amber' as const,
    total_checks: 5,
    passed_checks: 4,
    warned_checks: 1,
    failed_checks: 0,
    error_checks: 0,
    missing_checks: 0,
    latest_execution_at: '2026-10-28T08:00:00',
    critical_failure: false,
  }
  return {
    ...direct,
    asset_id: 5,
    aggregation_type: 'aggregated',
    direct,
    descendant_assets: 12,
    contributing_assets: 3,
    contributing_descendant_assets: 2,
    assets: [
      { asset_id: 5, name: 'Customer table', asset_type_name: 'Table', quality: direct },
      {
        asset_id: 6,
        name: 'Customer identifier',
        asset_type_name: 'Column',
        quality: { ...direct, score: '100.00', rag_status: 'green', total_checks: 1 },
      },
      {
        asset_id: 7,
        name: 'Customer email',
        asset_type_name: 'Column',
        quality: { ...direct, score: '0.00', rag_status: 'red', total_checks: 1 },
      },
    ],
    offset: 0,
    limit: 10,
    ...overrides,
  }
}
