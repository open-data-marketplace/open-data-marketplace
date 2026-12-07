import { flushPromises, mount } from '@vue/test-utils'
import { beforeEach, describe, expect, it, vi } from 'vitest'
import SourceOperationHistory from './SourceOperationHistory.vue'
import { listOperationHistory, getOperationHistory } from '../../services/sourceOperationHistory'
import type { ScanHistoryRead } from '../../services/sourceOperationHistory'
vi.mock('../../services/sourceOperationHistory', () => ({
  listOperationHistory: vi.fn(),
  getOperationHistory: vi.fn(),
  exportOperationHistory: vi.fn(),
}))
// Complete contract records preserve unknown historical measurements and source ownership.
function operation(id: number, values: Partial<ScanHistoryRead> = {}): ScanHistoryRead {
  return {
    id,
    source_system_id: 42,
    run_id: id,
    operation: 'metadata_scan',
    origin: 'manual',
    requested_by_id: null,
    correlation_id: null,
    connector_type: 'unity_catalog',
    configuration_revision: null,
    application_revision: null,
    context: {},
    status: 'succeeded',
    requested_at: '2026-11-28T10:00:00Z',
    started_at: null,
    completed_at: null,
    queue_seconds: null,
    execution_seconds: null,
    inventory_complete: null,
    counts: {},
    effective_scope: null,
    no_op_reason: null,
    error_code: null,
    message: null,
    action: null,
    errors: null,
    warnings: null,
    diagnostics: [],
    ...values,
  }
}
beforeEach(() => {
  vi.clearAllMocks()
  vi.mocked(listOperationHistory).mockResolvedValue({
    items: [operation(108), operation(107, { operation: 'catalog_listing' }), operation(106)],
    total: 3,
  })
})
describe('authorized operation history', () => {
  it('shows history without comparison controls or selection checkboxes', async () => {
    // History retains individual run inspection without the retired comparison workflow.
    const view = mount(SourceOperationHistory, { props: { systemId: 42, refreshKey: 0 } })
    await flushPromises()
    expect(view.findAll('input[type="checkbox"]')).toHaveLength(0)
    expect(view.text()).not.toContain('Compare (')
    expect(view.find('[aria-label="View operation 108"]').exists()).toBe(true)
    view.unmount()
  })
  it('rejects stale detail results after changing sources', async () => {
    let resolve!: (value: ScanHistoryRead) => void
    vi.mocked(getOperationHistory).mockImplementation(
      () =>
        new Promise((done) => {
          resolve = done
        }),
    )
    const view = mount(SourceOperationHistory, { props: { systemId: 42, refreshKey: 0 } })
    await flushPromises()
    await view.get('[aria-label="View operation 107"]').trigger('click')
    await view.setProps({ systemId: 43 })
    resolve(operation(107, { operation: 'catalog_listing' }))
    await flushPromises()
    expect(view.findComponent({ name: 'SourceOperationDetail' }).exists()).toBe(false)
    view.unmount()
  })
  it('clears inaccessible rows and offers retry after authorization fails', async () => {
    vi.mocked(listOperationHistory).mockRejectedValue(new Error('Forbidden'))
    const view = mount(SourceOperationHistory, { props: { systemId: 42, refreshKey: 0 } })
    await flushPromises()
    expect(view.get('[role="alert"]').text()).toContain('Check your access')
    expect(view.find('[aria-label="View operation 108"]').exists()).toBe(false)
    view.unmount()
  })
})

// Standalone lineage remains distinguishable even when its provider uses the SQL Warehouse.
it('shows lineage relationships and an independent history operation', async () => {
  vi.mocked(listOperationHistory).mockResolvedValueOnce({
    items: [
      operation(109, {
        operation: 'lineage_extraction',
        connector_type: 'databricks_sql_warehouse',
        counts: { relationships_created: 7 },
      }),
    ],
    total: 1,
  })
  const view = mount(SourceOperationHistory, { props: { systemId: 42, refreshKey: 0 } })
  await flushPromises()
  expect(view.text()).toContain('Lineage extraction')
  expect(view.text()).toContain('Relationships recorded')
  expect(view.text()).toContain('7 relationships')
  expect(view.get('option[value=lineage_extraction]').text()).toBe('Lineage extractions')
  view.unmount()
})
