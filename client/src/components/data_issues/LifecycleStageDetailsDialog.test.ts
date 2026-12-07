import { enableAutoUnmount, flushPromises, mount } from '@vue/test-utils'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import type { LifecycleStageDetails } from '../../services/generated/lifecycle_stage_details'
import LifecycleStageDetailsDialog from './LifecycleStageDetailsDialog.vue'

const getStage = vi.hoisted(() => vi.fn())
vi.mock('../../services/dataIssues', () => ({ getIssueLifecycleStage: getStage }))
enableAutoUnmount(afterEach)
beforeEach(() => getStage.mockReset())

function data(stage: LifecycleStageDetails['stage'] = 'PLANNED'): LifecycleStageDetails {
  // Saved values deliberately differ from the live issue; there is no live-issue prop to leak.
  return {
    stage,
    history: {
      event: null,
      current_version: {
        id: 22,
        revision_number: 3,
        parent_revision_id: 18,
        status: stage,
        change_type: 'PLANNING_COMPLETED',
        actor_name: 'Ada Lovelace',
        reason: null,
        created_at: '2026-10-29T08:30:00Z',
      },
      previous_version: null,
      source: 'User',
      captured_fields: [
        { field: 'priority', label: 'Priority', value: 'Medium', kind: 'value' },
        {
          field: 'remediation_approach',
          label: 'Remediation approach',
          value: 'The original agreed plan.',
          kind: 'text',
        },
        {
          field: 'actions.12.title',
          label: 'Remediation action: Correct mappings / Action',
          value: 'Correct mappings',
          kind: 'text',
        },
        {
          field: 'evidence.8.external_url',
          label: 'Evidence / External URL',
          value: 'javascript:alert(1)',
          kind: 'value',
        },
      ],
      changes: [],
      additional_information: [],
    },
  }
}
function open() {
  return mount(LifecycleStageDetailsDialog, {
    attachTo: document.body,
    props: { issueId: 15, stage: 'PLANNED' },
  })
}
describe('LifecycleStageDetailsDialog', () => {
  it('leads the completed Verification snapshot with its resolution details', async () => {
    const closure = data('VERIFICATION')
    closure.history!.captured_fields = [
      {
        field: 'verification_notes',
        label: 'Verification notes',
        value: 'All identifiers agree.',
        kind: 'text',
      },
      { field: 'closed_by', label: 'Resolved by', value: 'Ada Lovelace', kind: 'value' },
      { field: 'closed_at', label: 'Resolved at', value: '2026-10-31T20:00:00Z', kind: 'date' },
      {
        field: 'resolution_summary',
        label: 'Resolution summary',
        value: 'Corrected identifier mappings.',
        kind: 'text',
      },
    ]
    getStage.mockResolvedValue(closure)
    const wrapper = open()
    await wrapper.setProps({ stage: 'VERIFICATION' })
    await flushPromises()
    const text = wrapper.text()
    expect(text.indexOf('Resolution summary')).toBeLessThan(text.indexOf('Verification notes'))
    expect(text).toContain('Corrected identifier mappings.')
    expect(text).toContain('Resolved by')
    expect(text).toContain('Ada Lovelace')
  })
  it('renders selected historical values and grouped actions without editing controls', async () => {
    getStage.mockResolvedValue(data())
    const wrapper = open()
    expect(wrapper.get('[role="status"]').text()).toContain('Loading')
    await flushPromises()
    expect(getStage).toHaveBeenCalledWith(15, 'PLANNED')
    expect(wrapper.text()).toContain('Medium')
    expect(wrapper.text()).toContain('The original agreed plan.')
    expect(wrapper.text()).toContain('Ada Lovelace')
    expect(wrapper.text()).toContain('Version 3 · Planned')
    expect(wrapper.text()).toContain('Correct mappings')
    expect(wrapper.findAll('input, textarea, select, [role="combobox"], form')).toHaveLength(0)
    expect(wrapper.findAll('a')).toHaveLength(0)
    expect(wrapper.findAll('footer button').map((button) => button.text())).toEqual(['Close'])
  })
  it('shows an explicit missing snapshot without substituting values', async () => {
    getStage.mockResolvedValue({ stage: 'PLANNED', history: null })
    const wrapper = open()
    await flushPromises()
    expect(wrapper.text()).toContain('Historical details are not available')
    expect(wrapper.findAll('dl')).toHaveLength(0)
  })
  it('retries failed reads and keeps the dialog closable', async () => {
    getStage
      .mockRejectedValueOnce(new Error('History temporarily unavailable'))
      .mockResolvedValue(data())
    const wrapper = open()
    await flushPromises()
    expect(wrapper.get('[role="alert"]').text()).toContain('History temporarily unavailable')
    await wrapper.get('[role="alert"] button').trigger('click')
    await flushPromises()
    expect(wrapper.text()).toContain('Medium')
    expect(getStage).toHaveBeenCalledTimes(2)
  })
  it('ignores a stale response after switching stage and issue', async () => {
    let resolve: ((value: LifecycleStageDetails) => void) | undefined
    getStage
      .mockReturnValueOnce(
        new Promise<LifecycleStageDetails>((done) => {
          resolve = done
        }),
      )
      .mockResolvedValueOnce({ stage: 'TRIAGE', history: null })
    const wrapper = open()
    await wrapper.setProps({ issueId: 16, stage: 'TRIAGE' })
    await flushPromises()
    resolve?.(data())
    await flushPromises()
    expect(wrapper.text()).toContain('Triage details')
    expect(wrapper.text()).toContain('Historical details are not available')
    expect(wrapper.text()).not.toContain('Medium')
  })
  it.each(['footer', 'x', 'escape'])('closes through %s', async (method) => {
    getStage.mockResolvedValue(data())
    const wrapper = open()
    await flushPromises()
    if (method === 'footer') await wrapper.get('footer button').trigger('click')
    if (method === 'x') await wrapper.get('[aria-label="Close Planning details"]').trigger('click')
    if (method === 'escape') await wrapper.get('dialog').trigger('cancel')
    expect(wrapper.emitted('close')).toHaveLength(1)
  })
})
