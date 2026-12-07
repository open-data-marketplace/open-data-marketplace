import { enableAutoUnmount, flushPromises, mount } from '@vue/test-utils'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import HistoryDetailsDialog from './HistoryDetailsDialog.vue'
import type { IssueHistoryDetails } from '../../services/generated/issue_history_details'

const getDetails = vi.hoisted(() => vi.fn())
vi.mock('../../services/dataIssues', () => ({ getIssueHistoryDetails: getDetails }))
enableAutoUnmount(afterEach)
beforeEach(() => getDetails.mockReset())

function data(): IssueHistoryDetails {
  // The selected version is deliberately older than the issue's hypothetical latest revision.
  return {
    event: {
      id: 8,
      event_type: 'PLANNED',
      actor_kind: 'user',
      actor_id: 3,
      actor_name: 'Ada Lovelace',
      occurred_at: '2026-10-29T08:30:00Z',
      reason: 'Reviewed the correction plan',
      previous_value: null,
      new_value: null,
    },
    current_version: {
      id: 22,
      revision_number: 4,
      parent_revision_id: 18,
      status: 'PLANNED',
      change_type: 'PLANNED',
      actor_name: 'Ada Lovelace',
      reason: null,
      created_at: '2026-10-29T08:30:00Z',
    },
    previous_version: {
      id: 18,
      revision_number: 3,
      parent_revision_id: 12,
      status: 'TRIAGE',
      change_type: 'TRIAGE_COMPLETED',
      actor_name: 'Grace Hopper',
      reason: null,
      created_at: '2026-10-28T08:30:00Z',
    },
    source: 'User',
    captured_fields: [
      {
        field: 'planning_notes',
        label: 'Planning notes',
        value: 'Keep policy identifiers unique',
        kind: 'text',
      },
    ],
    changes: [
      {
        field: 'description',
        label: 'Description',
        before: 'The original policy description.',
        after: 'The corrected policy description.',
        kind: 'text',
      },
      { field: 'status', label: 'Status', before: 'Triage', after: 'Planned', kind: 'value' },
      {
        field: 'owner_id',
        label: 'Responsible owner',
        before: null,
        after: 'Ada Lovelace',
        kind: 'value',
      },
      {
        field: 'planning_notes',
        label: 'Planning notes',
        before: 'Old notes',
        after: null,
        kind: 'text',
      },
    ],
    additional_information: [],
  }
}
function open() {
  return mount(HistoryDetailsDialog, {
    attachTo: document.body,
    props: { issueId: 15, selection: { kind: 'event', id: 8 } },
  })
}
describe('HistoryDetailsDialog', () => {
  it('renders closure additions as a named person, formatted date and highlighted summary', async () => {
    const closure = data()
    closure.changes = [
      {
        field: 'resolution_summary',
        label: 'Resolution summary',
        before: null,
        after: 'Corrected identifiers.',
        kind: 'text',
      },
      { field: 'status', label: 'Status', before: 'Verification', after: 'Closed', kind: 'value' },
      {
        field: 'closed_by',
        label: 'Resolved by',
        before: null,
        after: 'Ada Lovelace',
        kind: 'value',
      },
      {
        field: 'closed_at',
        label: 'Resolved at',
        before: null,
        after: '2026-10-31T20:00:00Z',
        kind: 'date',
      },
    ]
    getDetails.mockResolvedValue(closure)
    const wrapper = open()
    await flushPromises()
    expect(wrapper.get('ins').text()).toBe('Corrected identifiers.')
    expect(wrapper.text()).toContain('Resolved by')
    expect(wrapper.text()).toContain('Ada Lovelace')
    expect(wrapper.text()).toContain('Verification')
    expect(wrapper.text()).toContain('Closed')
    expect(wrapper.text()).not.toContain('2026-10-31T20:00:00Z')
    expect(wrapper.text()).not.toContain('closed_by')
  })
  it('loads the selected event, renders exact changes and safely highlights text', async () => {
    getDetails.mockResolvedValue(data())
    const wrapper = open()
    expect(wrapper.get('[role="status"]').text()).toContain('Loading')
    await flushPromises()
    expect(getDetails).toHaveBeenCalledWith(15, 'event', 8)
    expect(wrapper.text()).toContain('Version 4 · Planned')
    expect(wrapper.text()).toContain('Version 3 · Triage')
    expect(wrapper.text()).toContain('Information captured')
    expect(wrapper.text()).toContain('Keep policy identifiers unique')
    expect(wrapper.text()).toContain('Field changes (4)')
    expect(wrapper.findAll('.history-change')).toHaveLength(4)
    const text = wrapper.get('.history-change')
    expect(text.get('del').text()).toContain('original')
    expect(text.get('ins').text()).toContain('corrected')
    expect(
      text
        .findAll('.history-value span')
        .some((span) => span.text().includes('policy description')),
    ).toBe(true)
    expect(wrapper.text()).toContain('Not set')
    expect(wrapper.text()).not.toContain('owner_id')
    expect(wrapper.findAll('input, textarea, select')).toHaveLength(0)
  })
  it('renders baseline additions without inventing a previous version', async () => {
    const baseline = data()
    baseline.previous_version = null
    baseline.changes = [
      {
        field: 'description',
        label: 'Description',
        before: null,
        after: '<script>not executable</script>',
        kind: 'text',
      },
    ]
    baseline.additional_information = [
      'This is the first recorded version. Populated values are shown as added.',
    ]
    getDetails.mockResolvedValue(baseline)
    const wrapper = open()
    await flushPromises()
    expect(wrapper.text()).toContain('(Baseline)')
    expect(wrapper.text()).not.toContain('Previous version')
    expect(wrapper.text()).toContain('This is the first recorded version')
    expect(wrapper.get('ins').text()).toBe('<script>not executable</script>')
    expect(wrapper.find('script').exists()).toBe(false)
  })
  it('shows empty changes while keeping event information', async () => {
    getDetails.mockResolvedValue({ ...data(), changes: [] })
    const wrapper = open()
    await flushPromises()
    expect(wrapper.text()).toContain('No field-level changes were recorded for this event.')
    expect(wrapper.text()).toContain('Remediation planned')
    expect(wrapper.findAll('.history-change')).toHaveLength(0)
  })
  it('clears the previous selection and ignores late responses', async () => {
    let finish!: (value: IssueHistoryDetails) => void
    getDetails.mockImplementationOnce(
      () =>
        new Promise((resolve) => {
          finish = resolve
        }),
    )
    const wrapper = open()
    const next = data()
    next.event = { ...next.event!, event_type: 'TRIAGE_COMPLETED', id: 9 }
    next.changes = []
    getDetails.mockResolvedValueOnce(next)
    await wrapper.setProps({ selection: { kind: 'event', id: 9 } })
    await flushPromises()
    finish(data())
    await flushPromises()
    expect(wrapper.text()).toContain('Triage completed')
    expect(wrapper.text()).not.toContain('Remediation planned')
    expect(wrapper.text()).toContain('Field changes (0)')
  })
  it('shows errors and retries without losing Close', async () => {
    getDetails.mockRejectedValueOnce(new Error('History service unavailable'))
    const wrapper = open()
    await flushPromises()
    expect(wrapper.get('[role="alert"]').text()).toContain('History service unavailable')
    getDetails.mockResolvedValueOnce(data())
    await wrapper.get('[role="alert"] button').trigger('click')
    await flushPromises()
    expect(wrapper.text()).toContain('Field changes (4)')
  })
  it.each(['footer', 'icon', 'escape'])('closes via %s', async (mode) => {
    getDetails.mockResolvedValue(data())
    const wrapper = open()
    await flushPromises()
    if (mode === 'footer') await wrapper.get('footer button').trigger('click')
    else if (mode === 'icon')
      await wrapper.get('button[aria-label="Close History details"]').trigger('click')
    else await wrapper.get('dialog').trigger('cancel')
    expect(wrapper.emitted('close')).toHaveLength(1)
  })
})
