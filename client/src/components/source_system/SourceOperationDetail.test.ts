import { mount } from '@vue/test-utils'
import { describe, expect, it, vi } from 'vitest'
import SourceOperationDetail from './SourceOperationDetail.vue'
import type { ScanHistoryRead } from '../../services/sourceOperationHistory'
vi.mock('./SourceScanScopeReport.vue', () => ({
  default: { name: 'SourceScanScopeReport', template: '<section data-test="scope-report" />' },
}))
// Complete failed-run evidence mirrors the captured request, not a guessed provider failure.
function operation(values: Partial<ScanHistoryRead> = {}): ScanHistoryRead {
  return {
    id: 51,
    run_id: 46,
    source_system_id: 2,
    operation: 'metadata_scan',
    origin: 'api',
    requested_by_id: 110,
    requester_label: 'Alex Morgan',
    correlation_id: 'support-51',
    connector_type: 'unity_catalog',
    configuration_revision: 'revision-1',
    application_revision: 'version-1',
    context: { requested_scope: { databases: ['unsupported'] } },
    status: 'failed',
    requested_at: '2026-11-28T11:17:10Z',
    started_at: '2026-11-28T11:17:11Z',
    completed_at: '2026-11-28T11:17:11Z',
    queue_seconds: 1,
    execution_seconds: 0,
    inventory_complete: false,
    counts: { assets_created: 0, assets_updated: 0, tables_discovered: 0, columns_discovered: 0 },
    effective_scope: { databases: ['unsupported'] },
    no_op_reason: null,
    error_code: 'invalid_configuration',
    message: 'The connector settings are invalid.',
    action: 'Review source settings.',
    errors: 1,
    warnings: 0,
    diagnostics: [
      {
        stage: 'execution',
        severity: 'error',
        code: 'invalid_configuration',
        occurrences: 1,
        message: 'The connector settings are invalid.',
        action: 'Review source settings.',
      },
    ],
    ...values,
  }
}
describe('scan detail redesign', () => {
  it('removes comparison and summarizes a stopped run without zero counters', async () => {
    const view = mount(SourceOperationDetail, {
      props: {
        operation: operation(),
        sourceName: 'Enterprise Unity Catalog demo',
        settingsAvailable: true,
      },
    })
    expect(view.text()).not.toContain('Compare run')
    expect(view.get('h2').text()).toBe('Metadata scan #46')
    expect(view.text()).toContain('Enterprise Unity Catalog demo')
    expect(view.text()).toContain('No metadata imported')
    expect(view.find('.sod-metrics').exists()).toBe(false)
    expect(view.text()).toContain('Unity Catalog requires a catalog scope')
    expect(view.findAll('.sod-resolution li')).toHaveLength(2)
    await view.get('.sod-close').trigger('click')
    expect(view.emitted('close')).toHaveLength(1)
    await view.get('.sod-settings').trigger('click')
    expect(view.emitted('settings')).toHaveLength(1)
  })
  it('does not claim unchanged inventory when historical measurements are absent', () => {
    const view = mount(SourceOperationDetail, {
      props: {
        operation: operation({
          counts: {},
          effective_scope: null,
          context: {},
          error_code: 'unknown_failure',
          message: null,
          diagnostics: [],
        }),
      },
    })
    expect(view.text()).toContain('Results not recorded')
    expect(view.text()).not.toContain('Existing inventory is unchanged')
    expect(view.text()).not.toContain('requires a catalog scope')
    expect(view.find('.sod-settings').exists()).toBe(false)
  })
  it('keeps successful metrics relevant to Unity Catalog and retains detailed counters in a disclosure', () => {
    const view = mount(SourceOperationDetail, {
      props: {
        operation: operation({
          status: 'succeeded',
          inventory_complete: true,
          error_code: null,
          message: null,
          diagnostics: [],
          counts: {
            catalogs_discovered: 1,
            schemas_discovered: 13,
            tables_discovered: 46,
            columns_discovered: 447,
            assets_updated: 24,
            attributes_updated: 10,
            fields_discovered: 0,
            collections_discovered: 0,
          },
        }),
      },
    })
    expect(view.get('.sod-metrics').text()).toContain('24')
    expect(view.get('.sod-metrics').text()).toContain('Not recorded')
    expect(view.get('.sod-metrics').text()).toContain('Not assessed')
    expect(view.get('.sod-metrics').text()).not.toContain('fields')
    expect(view.get('.sod-counter-details').text()).toContain('attributes updated')
    expect(view.get('.sod-notice').text()).toContain('Metadata scan completed')
    expect(view.find('[data-test="scope-report"]').exists()).toBe(true)
  })
  it('shows backend recovery advice for a configuration cause that the saved scope cannot explain', () => {
    const view = mount(SourceOperationDetail, {
      props: { operation: operation({ effective_scope: null, context: {} }) },
    })
    expect(view.get('.sod-resolution').text()).toContain('Review source settings.')
    expect(view.text()).not.toContain('Remove the database scope')
  })
  it('summarizes excluded-only no-op work without a zero-metric strip', () => {
    const view = mount(SourceOperationDetail, {
      props: {
        operation: operation({
          status: 'succeeded',
          error_code: null,
          message: null,
          diagnostics: [],
          no_op_reason: 'no_eligible_catalogs',
          counts: {
            assets_created: 0,
            tables_discovered: 0,
            columns_discovered: 0,
            containers_excluded: 12,
          },
        }),
      },
    })
    expect(view.text()).toContain('No metadata imported')
    expect(view.text()).toContain('no eligible catalogs')
    expect(view.find('.sod-metrics').exists()).toBe(false)
  })
  it('shows fractional execution timing and distinguishes work still in progress', async () => {
    const view = mount(SourceOperationDetail, {
      props: { operation: operation({ execution_seconds: 0.03 }) },
    })
    expect(view.text()).toContain('<1s')
    await view.setProps({
      operation: operation({
        status: 'running',
        execution_seconds: 0.03,
        error_code: null,
        message: null,
        diagnostics: [],
        inventory_complete: null,
        completed_at: null,
      }),
    })
    expect(view.text()).toContain('No metadata imported yet')
    expect(view.text()).toContain('In progress')
  })
})

it('summarizes successful catalog listings and keeps support copying in the fixed footer', () => {
  // Listing receipts expose only catalog results and do not imply an Asset import.
  const view = mount(SourceOperationDetail, {
    props: {
      operation: operation({
        id: 71,
        run_id: null,
        operation: 'catalog_listing',
        status: 'succeeded',
        inventory_complete: true,
        effective_scope: { catalogs_only: true },
        context: {},
        error_code: null,
        message: null,
        errors: 0,
        warnings: 0,
        diagnostics: [],
        counts: { catalogs_discovered: 3935 },
      }),
    },
  })
  expect(view.get('h2').text()).toBe('Catalog listing #71')
  expect(view.get('.sod-notice').text()).toContain(
    '3,935 catalogs returned. No metadata was imported.',
  )
  expect(view.get('.sod-metrics').text()).toContain('Catalogs returned')
  expect(view.get('.sod-diagnostics-empty').text()).toBe('No errors or warnings recorded.')
  expect(view.find('.sod-footer .sod-copy').exists()).toBe(true)
  expect(view.find('.sod-settings').exists()).toBe(false)
  expect(view.find('[data-test="scope-report"]').exists()).toBe(false)
  view.unmount()
})

// Optional SQL failures remain visible without replacing the metadata scan outcome.
it('shows the independent runtime lineage result', () => {
  const view = mount(SourceOperationDetail, {
    props: {
      operation: operation({
        status: 'succeeded',
        errors: 0,
        warnings: 0,
        diagnostics: [],
        runtime_lineage_result: {
          status: 'error',
          label: 'Databricks runtime table lineage',
          complete: false,
          diagnostics: ['Runtime lineage access was denied.', 'Check CAN USE on the warehouse.'],
        },
      }),
      sourceName: 'Unity Catalog',
    },
  })
  expect(view.get('[aria-label="Runtime lineage"]').text()).toContain(
    'Runtime lineage access was denied.',
  )
  expect(view.text()).toContain('Check CAN USE on the warehouse.')
  expect(view.text()).toContain('No metadata errors or warnings recorded.')
})
