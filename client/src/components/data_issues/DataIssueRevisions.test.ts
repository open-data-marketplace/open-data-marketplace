import { enableAutoUnmount, flushPromises, mount } from '@vue/test-utils'
import { afterEach, describe, expect, it, vi } from 'vitest'
import DataIssueRevisions from './DataIssueRevisions.vue'

const revisionsMock = vi.hoisted(() => vi.fn())
vi.mock('../../services/dataIssues', () => ({
  getIssueRevisions: revisionsMock,
}))
enableAutoUnmount(afterEach)

describe('DataIssueRevisions', () => {
  it('opens the selected recorded revision, including the first baseline', async () => {
    // Both baseline and later versions can open the same read-only details dialog.
    revisionsMock.mockResolvedValue([
      {
        id: 2,
        revision_number: 2,
        parent_revision_id: 1,
        status: 'TRIAGE',
        change_type: 'EDITED',
        actor_name: 'Ada',
      },
      {
        id: 1,
        revision_number: 1,
        parent_revision_id: null,
        status: 'NEW',
        change_type: 'CREATED',
        actor_name: 'Ada',
      },
    ])
    const wrapper = mount(DataIssueRevisions, { props: { issueId: 7, version: 2 } })
    await flushPromises()
    await wrapper.get('button:not(:disabled)').trigger('click')
    await flushPromises()
    await wrapper.findAll('button')[1].trigger('click')
    expect(wrapper.emitted('select')).toEqual([[2], [1]])
    expect(wrapper.text()).toContain('Version 2 · Triage')
    expect(wrapper.text()).toContain('Version 1 · New')
  })
})
