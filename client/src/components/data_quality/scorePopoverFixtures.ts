import type { DataQualityOverviewItem, DataQualityScoreDetails } from '../../services/dataQuality'

export function scoreItem(id = 5): DataQualityOverviewItem {
  return {
    asset: {
      id,
      name: `Asset ${id}`,
      asset_type_id: 1,
      asset_type_name: 'Table',
      source_system_id: null,
    },
    asset_record: {
      id,
      asset_type_id: 1,
      name: `Asset ${id}`,
      display_name: null,
      description: null,
      status: 'active',
      origin: 'manual',
      source_system_id: null,
      external_id: null,
      external_qualified_name: null,
      external_url: null,
      metadata_json: null,
      created_at: '2026-10-28T08:00:00',
      updated_at: '2026-10-28T08:00:00',
      first_discovered_at: null,
      last_seen_at: null,
      metadata_updated_at: null,
    },
    score: '66.67',
    rag_status: 'red',
    coverage: '100',
    assessed_at: '2026-10-28T08:00:00',
    total_checks: 3,
    active_checks: 3,
    evaluated_checks: 3,
    passed_checks: 2,
    warned_checks: 0,
    failed_checks: 1,
    error_checks: 0,
    last_execution_at: '2026-10-28T08:00:00',
  }
}

export function scoreDetails(
  overrides: Partial<DataQualityScoreDetails> = {},
): DataQualityScoreDetails {
  const item = scoreItem()
  return {
    ...item,
    coverage: '100',
    missing_checks: 0,
    critical_failure: false,
    scope: 'direct',
    latest_execution_at: item.last_execution_at,
    offset: 0,
    limit: 5,
    checks: [
      {
        id: 1,
        name: 'Completeness',
        outcome: 'fail',
        severity: 'medium',
        weight: '1',
        result: {
          id: 1,
          check_id: 1,
          execution_id: 1,
          outcome: 'fail',
          record_status: 'current',
          measured_value: '91.2',
          measured_value_json: { unit: 'percent' },
          threshold_json: { minimum: 95 },
          message: 'Below threshold',
          executed_at: '2026-10-28T08:00:00',
          created_at: '2026-10-28T08:00:00',
        },
      },
      { id: 2, name: 'Row count', outcome: 'pass', severity: 'low', weight: '1', result: null },
      {
        id: 3,
        name: 'Identifier uniqueness',
        outcome: 'pass',
        severity: 'medium',
        weight: '1',
        result: null,
      },
    ],
    ...overrides,
  }
}
