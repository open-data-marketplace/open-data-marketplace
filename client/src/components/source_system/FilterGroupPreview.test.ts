import { flushPromises, mount } from '@vue/test-utils'
import { afterEach, describe, expect, it, vi } from 'vitest'
import FilterGroupPreview from './FilterGroupPreview.vue'
import { previewGroupFilter } from '../../services/sourceFilterGroups'
import type { FilterPreviewRead } from '../../services/generated/filter_preview_read'
vi.mock('../../services/sourceFilterGroups', () => ({ previewGroupFilter: vi.fn() }))
const result: FilterPreviewRead = {
  target: 'table',
  namespace_label: 'Schema',
  population: 'Known tables and views',
  complete: true,
  notice: null,
  snapshot_at: null,
  policy_id: 2,
  policy_revision: 1,
  excluded: {
    count: 48,
    known_count: 48,
    items: [
      {
        identity: 'unity_catalog://source/banking/test/tmp_snapshot',
        catalog: 'banking',
        namespace: 'test',
        name: 'tmp_snapshot',
        matched_by: 'Temporary tables',
        inherited: false,
      },
    ],
  },
  included: {
    count: 1,
    known_count: 1,
    items: [
      {
        identity: 'kept',
        catalog: 'banking',
        namespace: 'live',
        name: 'payments',
        matched_by: 'Source inclusion',
        inherited: false,
      },
    ],
  },
}
function render() {
  // Shell behavior is covered in browser tests; this unit isolates preview request lifetime and result states.
  return mount(FilterGroupPreview, {
    props: {
      sourceId: 13,
      groupId: 4,
      groupName: 'Banking',
      request: {
        candidate: { name: 'Temporary tables', kind: 'table', pattern: '^tmp_.*', match: 'regex' },
      },
    },
    global: {
      stubs: { MarketplaceDialog: { template: '<section><slot/><slot name="footer"/></section>' } },
    },
  })
}
afterEach(() => vi.clearAllMocks())
describe('Read-only filter preview', () => {
  it('shows counts, attribution and both bounded result sets', async () => {
    vi.mocked(previewGroupFilter).mockResolvedValue(result)
    const wrapper = render()
    await flushPromises()
    expect(wrapper.text().replace(/\s+/g, ' ')).toContain('Excluded 48')
    expect(wrapper.text()).toContain('tmp_snapshot')
    expect(wrapper.text()).toContain('Direct match')
    expect(wrapper.text()).toContain('Showing first 1 of 48 excluded assets')
    await wrapper.get('[role="tab"][aria-selected="false"]').trigger('click')
    expect(wrapper.text()).toContain('payments')
    wrapper.unmount()
  })
  it('labels incomplete known counts and recovers from backend errors', async () => {
    vi.mocked(previewGroupFilter)
      .mockRejectedValueOnce(new Error('Invalid regular expression'))
      .mockResolvedValue({
        ...result,
        complete: false,
        notice: 'Metadata is incomplete',
        excluded: { ...result.excluded, count: null },
      })
    const wrapper = render()
    await flushPromises()
    expect(wrapper.get('[role="alert"]').text()).toContain('Invalid regular expression')
    await wrapper.get('.retry-notice button').trigger('click')
    await flushPromises()
    expect(wrapper.text().replace(/\s+/g, ' ')).toContain('Excluded 48 known')
    expect(wrapper.text()).toContain('Metadata is incomplete')
    wrapper.unmount()
  })
  it('aborts pending requests when closed so late results cannot update the dialog', async () => {
    vi.mocked(previewGroupFilter).mockReturnValue(new Promise(() => {}))
    const wrapper = render()
    await flushPromises()
    const signal = vi.mocked(previewGroupFilter).mock.lastCall![3]!
    expect(signal.aborted).toBe(false)
    wrapper.unmount()
    expect(signal.aborted).toBe(true)
  })
})
