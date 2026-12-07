import { flushPromises, mount } from '@vue/test-utils'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import AppSelect from '../shared/AppSelect.vue'
import FilterGroupHistory from './FilterGroupHistory.vue'
import { groupActivity, groupRuns } from '../../services/sourceFilterGroups'
import type { GroupActivity } from '../../services/generated/group_activity'
import type { FilterGroupPolicyRead } from '../../services/generated/filter_group_policy_read'
vi.mock('../../services/sourceFilterGroups', () => ({
  groupActivity: vi.fn(),
  groupRuns: vi.fn(),
}))
const policy: FilterGroupPolicyRead = {
  id: 11,
  source_system_id: 13,
  group_id: 5,
  version: 1,
  revision: 1,
  group_revision: 1,
  status: 'published',
  settings: {
    scope_rules: [
      {
        name: 'Temporary tables',
        kind: 'table',
        pattern: '^tmp_.*',
        match: 'regex',
        action: 'exclude',
      },
    ],
  },
  author_id: 38,
  published_at: null,
  created_at: '',
  updated_at: '',
}
const event: GroupActivity = {
  id: 4,
  actor: 'giulia.romano',
  timestamp: '2026-11-17T16:42:00Z',
  summary: 'Updated filter policy',
  label: 'Updated exclusion filters',
  category: 'filter_policies',
  policy_version: 1,
  details: [
    {
      kind: 'edited',
      label: 'Edited filter',
      before_filter: {
        name: 'Temporary tables',
        target: 'table',
        match: 'regex',
        expression: '^tmp_.*',
      },
      after_filter: {
        name: 'Temporary tables',
        target: 'table',
        match: 'glob',
        expression: 'scratch_*',
      },
    },
  ],
}
const wrappers: ReturnType<typeof mount>[] = []
function render() {
  // Mount the actual select/table controls; service fixtures never mutate policy data.
  const wrapper = mount(FilterGroupHistory, {
    props: { sourceId: 13, groupId: 5, policies: [policy], policiesLoading: false },
    attachTo: document.body,
  })
  wrappers.push(wrapper)
  return wrapper
}
beforeEach(() => {
  vi.mocked(groupActivity).mockResolvedValue([event])
  vi.mocked(groupRuns).mockResolvedValue([])
})
afterEach(() => {
  wrappers.splice(0).forEach((wrapper) => wrapper.unmount())
  vi.clearAllMocks()
})
describe('Filter Group History', () => {
  it('shows compact policy versions and expands persisted before/after details', async () => {
    const wrapper = render()
    await flushPromises()
    expect(wrapper.text()).toContain('Version 1')
    expect(wrapper.text()).toContain('1 exclusion')
    expect(wrapper.text()).toContain('giulia.romano')
    expect(wrapper.get('time').attributes('datetime')).toBe(event.timestamp)
    const expand = wrapper.get('button[aria-expanded="false"][aria-controls*="event-"]')
    await expand.trigger('click')
    expect(expand.attributes('aria-expanded')).toBe('true')
    expect(wrapper.findAll('code').map((code) => code.text())).toEqual(['^tmp_.*', 'scratch_*'])
    expect(wrapper.text()).toContain('Before:')
    expect(wrapper.text()).toContain('No scan results recorded for this mapping group.')
    await wrapper.get('button[aria-label="View filters for version 1"]').trigger('click')
    expect(wrapper.emitted('view')).toEqual([[policy]])
  })
  it('pages and requests categories on the server rather than filtering the first page', async () => {
    const events = Array.from({ length: 31 }, (_, index) => ({
      ...event,
      id: 40 - index,
      details: [],
    }))
    vi.mocked(groupActivity).mockImplementation(async (_source, _group, offset = 0) =>
      events.slice(offset, offset + 21),
    )
    const wrapper = render()
    await flushPromises()
    expect(wrapper.findAll('tbody tr')).toHaveLength(20)
    await wrapper
      .findAll('button')
      .find((button) => button.text() === 'Older activity')!
      .trigger('click')
    await flushPromises()
    expect(wrapper.findAll('tbody tr')).toHaveLength(11)
    expect(vi.mocked(groupActivity).mock.lastCall![2]).toBe(20)
    wrapper.findComponent(AppSelect).vm.$emit('update:modelValue', 'authorized_users')
    await flushPromises()
    expect(groupActivity).toHaveBeenLastCalledWith(
      13,
      5,
      0,
      'authorized_users',
      expect.any(AbortSignal),
      21,
    )
  })
  it('keeps old summary-only events clean and distinguishes empty filtered activity', async () => {
    vi.mocked(groupActivity)
      .mockResolvedValueOnce([
        { id: 1, actor: 'System', timestamp: event.timestamp, summary: 'Legacy summary' },
      ])
      .mockResolvedValue([])
    const wrapper = render()
    await flushPromises()
    expect(wrapper.text()).toContain('Legacy summary')
    expect(wrapper.find('button[aria-controls*="event-"]').exists()).toBe(false)
    wrapper.findComponent(AppSelect).vm.$emit('update:modelValue', 'filter_policies')
    await flushPromises()
    expect(wrapper.text()).toContain('No matching activity for this category.')
  })
  it('clears group data and ignores late responses while results are loading', async () => {
    let resolve: ((value: GroupActivity[]) => void) | undefined
    vi.mocked(groupActivity)
      .mockImplementationOnce(
        () =>
          new Promise((done) => {
            resolve = done
          }),
      )
      .mockResolvedValue([])
    let resolveRuns: ((value: []) => void) | undefined
    vi.mocked(groupRuns)
      .mockImplementationOnce(
        () =>
          new Promise((done) => {
            resolveRuns = done
          }),
      )
      .mockResolvedValue([])
    const wrapper = render()
    await flushPromises()
    expect(wrapper.text()).toContain('Loading scan results…')
    expect(wrapper.text()).not.toContain('No scan results recorded')
    const oldSignal = vi.mocked(groupActivity).mock.calls[0][4]!
    await wrapper.setProps({ groupId: 6 })
    await flushPromises()
    expect(oldSignal.aborted).toBe(true)
    resolve?.([event])
    resolveRuns?.([])
    await flushPromises()
    expect(wrapper.text()).not.toContain('giulia.romano')
    expect(wrapper.text()).toContain('No audit activity recorded for this mapping group.')
  })
  it('shows an error and retries without displaying a false empty state', async () => {
    vi.mocked(groupActivity)
      .mockRejectedValueOnce(new Error('Activity unavailable'))
      .mockResolvedValue([event])
    const wrapper = render()
    await flushPromises()
    expect(wrapper.get('[role="alert"]').text()).toContain('Activity unavailable')
    expect(wrapper.text()).not.toContain('No audit activity')
    await wrapper.get('.retry-notice button').trigger('click')
    await flushPromises()
    expect(wrapper.text()).toContain('Updated exclusion filters')
  })
})
