import { flushPromises, mount } from '@vue/test-utils'
import { describe, expect, it, vi } from 'vitest'
import SourceSystemRecords from './SourceSystemRecords.vue'
import * as api from '../../services/sourceSystems'
vi.mock('../../services/sourceSystems', () => ({
  listSourceSyncRuns: vi.fn(),
  listSourceRelationships: vi.fn(),
}))
describe('source scan counts', () => {
  it('keeps tables and views separate in persisted scan history', async () => {
    // Connector table/view counters must remain independently reviewable after a scan.
    vi.mocked(api.listSourceSyncRuns).mockResolvedValue({
      items: [
        {
          id: 1,
          status: 'succeeded',
          trigger_type: 'manual',
          created_at: '2026-11-08T01:00:00',
          tables_discovered: 12,
          views_discovered: 7,
          schemas_discovered: 2,
          databases_discovered: 0,
          columns_discovered: 30,
          assets_created: 0,
          assets_updated: 0,
          assets_marked_missing: 0,
          attributes_updated: 0,
        } as Awaited<ReturnType<typeof api.listSourceSyncRuns>>['items'][number],
      ],
      total: 1,
    })
    const wrapper = mount(SourceSystemRecords, {
      props: { systemId: 18, kind: 'history', refreshKey: 0 },
    })
    await flushPromises()
    expect(wrapper.findAll('th').map((n) => n.text())).toContain('Tables')
    await wrapper.get('[aria-label="Toggle details for scan 1"]').trigger('click')
    expect(wrapper.get('.scan-more-details').text()).toContain('Views7')
    expect(wrapper.findAll('.scan-row td')[4]?.text()).toBe('12')
    wrapper.unmount()
  })
})
