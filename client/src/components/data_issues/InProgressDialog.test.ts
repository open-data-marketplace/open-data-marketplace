import { enableAutoUnmount, flushPromises, mount } from '@vue/test-utils'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { ApiError } from '../../services/auth'
import { startIssueRemediation } from '../../services/dataIssues'
import InProgressDialog from './InProgressDialog.vue'

vi.mock('../../services/dataIssues', () => ({ startIssueRemediation: vi.fn() }))
enableAutoUnmount(afterEach)
afterEach(() => vi.unstubAllGlobals())
beforeEach(() => vi.resetAllMocks())

function open(remediationActionCount: number | null = 2) {
  return mount(InProgressDialog, {
    attachTo: document.body,
    props: {
      issueId: 15,
      version: 6,
      responsibleOwner: 'Amelie Laurent',
      targetResolutionDate: '24 Nov 2026',
      priority: 'High',
      remediationActionCount,
    },
  })
}

describe('remediation confirmation', () => {
  it('shows only the four read-only planning values in a labelled modal', () => {
    const wrapper = open()
    expect(wrapper.get('dialog').attributes('aria-modal')).toBe('true')
    expect(wrapper.get('h2').text()).toBe('Start remediation')
    expect(wrapper.findAll('dt').map((row) => row.text())).toEqual([
      'Responsible owner',
      'Target resolution date',
      'Priority',
      'Remediation actions',
    ])
    expect(wrapper.findAll('dd').map((row) => row.text())).toEqual([
      'Amelie Laurent',
      '24 Nov 2026',
      'High',
      '2 actions',
    ])
    expect(wrapper.find('input, select, textarea, form').exists()).toBe(false)
    expect(wrapper.get('h2').attributes('id')).toBe(
      wrapper.get('dialog').attributes('aria-labelledby'),
    )
    expect(wrapper.get('[autofocus]').element).toBe(document.activeElement)
  })
  it.each([0, 1])('renders the actual count of %i actions', (count) => {
    expect(open(count).findAll('dd')[3].text()).toBe(
      `${count} ${count === 1 ? 'action' : 'actions'}`,
    )
  })
  it('distinguishes unavailable work from a successfully loaded empty plan', () => {
    expect(open(null).findAll('dd')[3].text()).toBe('Unavailable')
  })
  it.each(['close', 'cancel', 'escape', 'native cancel', 'backdrop'])(
    'supports %s dismissal',
    async (method) => {
      const wrapper = open()
      if (method === 'close') await wrapper.get('.tag-icon-button').trigger('click')
      if (method === 'cancel') await wrapper.get('[autofocus]').trigger('click')
      if (method === 'escape') await wrapper.get('dialog').trigger('keydown', { key: 'Escape' })
      if (method === 'native cancel') await wrapper.get('dialog').trigger('cancel')
      if (method === 'backdrop') await wrapper.get('dialog').trigger('click')
      expect(wrapper.emitted('close')).toHaveLength(1)
      expect(startIssueRemediation).not.toHaveBeenCalled()
    },
  )
  it('prevents duplicate submissions and dismissal while the start is pending', async () => {
    vi.mocked(startIssueRemediation).mockReturnValue(new Promise(() => {}))
    const wrapper = open()
    await wrapper.get('.in-progress-primary').trigger('click')
    await wrapper.get('.in-progress-primary').trigger('click')
    await wrapper.get('dialog').trigger('keydown', { key: 'Escape' })
    await wrapper.get('dialog').trigger('cancel')
    await wrapper.get('dialog').trigger('click')
    expect(
      wrapper.findAll('button').every((button) => button.attributes('disabled') !== undefined),
    ).toBe(true)
    expect(wrapper.text()).toContain('Starting…')
    expect(startIssueRemediation).toHaveBeenCalledExactlyOnceWith(15, {
      expected_version: 6,
      reason: 'Remediation started from the agreed plan.',
    })
    expect(wrapper.emitted('close')).toBeUndefined()
    expect(wrapper.emitted('completed')).toBeUndefined()
  })
  it('retains the dialog, reports errors and permits retry with the reviewed version', async () => {
    vi.mocked(startIssueRemediation).mockRejectedValue(new Error('Service unavailable'))
    const wrapper = open()
    await wrapper.setProps({ version: 8 })
    await wrapper.get('.in-progress-primary').trigger('click')
    await flushPromises()
    expect(wrapper.get('[role="alert"]').text()).toBe('Service unavailable')
    expect(document.activeElement).toBe(wrapper.get('[role="alert"]').element)
    expect(wrapper.emitted('completed')).toBeUndefined()
    expect(wrapper.text()).not.toMatch(/saved|completed|successfully/i)
    await wrapper.get('.in-progress-primary').trigger('click')
    await flushPromises()
    expect(startIssueRemediation).toHaveBeenCalledTimes(2)
    expect(startIssueRemediation).toHaveBeenLastCalledWith(15, {
      expected_version: 6,
      reason: 'Remediation started from the agreed plan.',
    })
  })
  it('requires cancel and reload after a version conflict instead of retrying stale data', async () => {
    vi.mocked(startIssueRemediation).mockRejectedValue(new ApiError('Changed', 409))
    const wrapper = open()
    await wrapper.get('.in-progress-primary').trigger('click')
    await flushPromises()
    expect(wrapper.get('[role="alert"]').text()).toContain('Cancel and reload')
    expect(wrapper.get('.in-progress-primary').attributes('disabled')).toBeDefined()
    await wrapper.get('.in-progress-primary').trigger('click')
    expect(startIssueRemediation).toHaveBeenCalledTimes(1)
    await wrapper.get('[autofocus]').trigger('click')
    expect(wrapper.emitted('close')).toHaveLength(1)
  })
  it('returns keyboard focus to the opening action', () => {
    const trigger = document.createElement('button')
    document.body.append(trigger)
    trigger.focus()
    const wrapper = open()
    expect(document.activeElement).toBe(wrapper.get('[autofocus]').element)
    wrapper.unmount()
    expect(document.activeElement).toBe(trigger)
    trigger.remove()
  })
})
