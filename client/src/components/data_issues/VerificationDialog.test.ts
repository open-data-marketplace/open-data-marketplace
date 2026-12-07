import { enableAutoUnmount, flushPromises, mount } from '@vue/test-utils'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import type { IssueDetail } from '../../services/generated/issue_detail'
import type { ActionRead } from '../../services/generated/action_read'
import { chooseSelectOption } from '../../testUtils'
import AppSelect from '../shared/AppSelect.vue'
import VerificationDialog from './VerificationDialog.vue'
import { completeIssueVerification } from '../../services/dataIssues'
import { ApiError } from '../../services/auth'

vi.mock('../../services/dataIssues', () => ({ completeIssueVerification: vi.fn() }))
enableAutoUnmount(afterEach)
beforeEach(() => {
  vi.clearAllMocks()
  vi.stubGlobal('fetch', vi.fn())
  vi.mocked(completeIssueVerification).mockResolvedValue({
    ...issue,
    status: 'CLOSED',
    version: 10,
  })
})
afterEach(() => {
  expect(fetch).not.toHaveBeenCalled()
  vi.unstubAllGlobals()
})
const issue: IssueDetail = {
  id: 15,
  reference: 'DI-15',
  title: 'Review recovery allocation',
  category: 'PRODUCT_CONTRACT',
  status: 'VERIFICATION',
  closure_outcome: null,
  severity: 'high',
  priority: 'high',
  owner: { id: 46, name: 'Amelie Laurent' },
  data_domain: { id: 7, name: 'Reinsurance' },
  primary_subject: {
    id: 1,
    role: 'PRIMARY',
    subject_type: 'data_product',
    subject_id: 20,
    name: 'Recovery data',
  },
  target_at: '2026-11-24T12:00:00Z',
  created_at: '2026-10-29T08:00:00Z',
  updated_at: '2026-10-29T09:00:00Z',
  blocked: false,
  overdue: false,
  version: 8,
  allowed_actions: ['verify_and_close'],
  description: 'Recovery allocation needs review.',
  expected_state: 'Recovery records agree.',
  business_impact: 'Reinsurance analysis is delayed.',
  reporter: { id: 46, name: 'Amelie Laurent' },
  suggested_assignee_id: null,
  origin: 'MANUAL',
  root_cause: null,
  acceptance_criteria: 'All treaty identifiers reconcile.',
  resolution_summary: null,
  blocked_reason: null,
  verified_at: null,
  closed_at: null,
  duplicate_of_id: null,
  risk_acceptance_rationale: null,
  risk_review_at: null,
  subjects: [],
}
const actions: ActionRead[] = [1, 2].map((id) => ({
  id,
  issue_id: 15,
  title: `Reviewed action ${id}`,
  description: null,
  assigned_to_id: null,
  application_domain_id: null,
  status: id === 1 ? 'DONE' : 'TODO',
  target_at: issue.target_at,
  completed_at: id === 1 ? '2026-11-20T12:00:00Z' : null,
  completion_summary: null,
  cancellation_reason: null,
  version: 1,
}))
function open() {
  return mount(VerificationDialog, {
    attachTo: document.body,
    props: {
      issue,
      actions,
      people: {},
      formatDate: (value) =>
        value
          ? new Intl.DateTimeFormat(undefined, { dateStyle: 'medium' }).format(new Date(value))
          : 'Not set',
    },
  })
}
describe('verification completion', () => {
  it('shows actual context and action states without invented completion or acceptance data', async () => {
    const wrapper = open()
    expect(wrapper.get('h2').text()).toBe('Verify resolution')
    expect(wrapper.get('dialog').attributes('aria-modal')).toBe('true')
    expect(wrapper.get('#verification-result').text()).toContain('Passed')
    expect(wrapper.get('#verification-method').text()).toContain('Data quality check')
    expect(wrapper.get('.verification-sidebar').text()).toContain(
      'All treaty identifiers reconcile.',
    )
    expect(wrapper.get('.verification-sidebar').text()).toContain('Recovery records agree.')
    expect(wrapper.get('.verification-sidebar').text()).toContain('Amelie Laurent')
    expect(wrapper.get('.verification-actions').text()).toContain('To do')
    expect(wrapper.findAll('.verification-completed')).toHaveLength(1)
    await wrapper.setProps({ issue: { ...issue, acceptance_criteria: null }, actions: [] })
    expect(wrapper.text()).toContain('Not recorded.')
    expect(wrapper.text()).toContain('No remediation actions.')
    await wrapper.setProps({ actionsUnavailable: true })
    expect(wrapper.text()).toContain('Remediation actions are unavailable.')
  })
  it.each(['Passed', 'Failed'])('validates and saves the reviewed %s outcome', async (outcome) => {
    const wrapper = open()
    await chooseSelectOption(wrapper, 'verification-result', outcome)
    expect(wrapper.get('.verification-primary').text()).toBe(
      outcome === 'Passed' ? 'Verify and resolve' : 'Return to remediation',
    )
    await wrapper.get('#verification-notes').setValue('   ')
    if (outcome === 'Passed')
      await wrapper.get('#resolution-summary').setValue('  Corrected identifier mappings.  ')
    await wrapper.get('form').trigger('submit')
    expect(wrapper.get('#verification-notes').attributes('aria-invalid')).toBe('true')
    expect(document.activeElement).toBe(wrapper.get('#verification-notes').element)
    expect(wrapper.emitted('close')).toBeUndefined()
    expect(completeIssueVerification).not.toHaveBeenCalled()
    await wrapper
      .get('#verification-notes')
      .setValue('Compared the repaired records against the agreed criteria.')
    await wrapper.get('form').trigger('submit')
    await flushPromises()
    expect(completeIssueVerification).toHaveBeenCalledExactlyOnceWith(
      15,
      {
        expected_version: 8,
        verification_result: outcome === 'Passed' ? 'PASSED' : 'FAILED',
        verification_method: 'DATA_QUALITY_CHECK',
        verification_notes: 'Compared the repaired records against the agreed criteria.',
        verification_comments: null,
        ...(outcome === 'Passed' ? { resolution_summary: 'Corrected identifier mappings.' } : {}),
      },
      [],
    )
    expect(wrapper.emitted('completed')).toHaveLength(1)
    expect(issue.status).toBe('VERIFICATION')
  })
  it('requires valid result and method, focusing the first invalid select', async () => {
    const wrapper = open()
    await wrapper.get('#resolution-summary').setValue('Corrected identifier mappings.')
    const selects = wrapper.findAllComponents(AppSelect)
    selects[0].vm.$emit('update:modelValue', '')
    selects[1].vm.$emit('update:modelValue', '')
    await wrapper.get('form').trigger('submit')
    expect(wrapper.text()).toContain('Choose a verification result.')
    expect(wrapper.text()).toContain('Choose a verification method.')
    expect(document.activeElement).toBe(wrapper.get('#verification-result').element)
    expect(wrapper.emitted('close')).toBeUndefined()
  })
  it('counts both text fields and enforces the exact 1000-character limits', async () => {
    const wrapper = open()
    await wrapper.get('#verification-notes').setValue('n'.repeat(1000))
    await wrapper.get('#verification-comments').setValue('c'.repeat(1000))
    expect(wrapper.get('#verification-notes-count').text()).toBe('1000/1000')
    expect(wrapper.get('#verification-comments-count').text()).toBe('1000/1000')
    expect(wrapper.get('#verification-notes').attributes('maxlength')).toBe('1000')
    await wrapper.get('#verification-comments').setValue('c'.repeat(1001))
    await wrapper.get('form').trigger('submit')
    expect(wrapper.get('#verification-comments').attributes('aria-invalid')).toBe('true')
    expect(wrapper.emitted('close')).toBeUndefined()
  })
  it('requires a separate final summary only for Passed and counts its exact limit', async () => {
    const wrapper = open()
    expect(wrapper.get('#resolution-summary').element).toHaveProperty('value', '')
    await wrapper.get('#verification-notes').setValue('All corrected identifiers agree.')
    await wrapper.get('#resolution-summary').setValue('   ')
    await wrapper.get('form').trigger('submit')
    expect(document.activeElement).toBe(wrapper.get('#resolution-summary').element)
    expect(wrapper.get('#resolution-summary').attributes('aria-invalid')).toBe('true')
    expect(completeIssueVerification).not.toHaveBeenCalled()
    await wrapper.get('#resolution-summary').setValue('s'.repeat(10000))
    expect(wrapper.get('#resolution-summary-count').text()).toBe('10000/10000')
    await wrapper.get('#resolution-summary').setValue('s'.repeat(10001))
    await wrapper.get('form').trigger('submit')
    expect(wrapper.text()).toContain('Use at most 10,000 characters.')
    await chooseSelectOption(wrapper, 'verification-result', 'Failed')
    expect(wrapper.get('#resolution-summary').attributes('aria-required')).toBe('false')
    await wrapper.get('form').trigger('submit')
    await flushPromises()
    expect(vi.mocked(completeIssueVerification).mock.calls[0][1]).not.toHaveProperty(
      'resolution_summary',
    )
  })
  it('shows a backend resolution error at the field without discarding the draft', async () => {
    vi.mocked(completeIssueVerification).mockRejectedValueOnce(
      new ApiError('Resolution summary is required for Passed verification', 422),
    )
    const wrapper = open()
    await wrapper.get('#resolution-summary').setValue('Corrected identifier mappings.')
    await wrapper.get('#verification-notes').setValue('Reviewed records agree.')
    await wrapper.get('form').trigger('submit')
    await flushPromises()
    expect(wrapper.get('#resolution-summary-error').text()).toContain('Resolution summary')
    expect(wrapper.emitted('completed')).toBeUndefined()
    expect(wrapper.get('#resolution-summary').element).toHaveProperty(
      'value',
      'Corrected identifier mappings.',
    )
  })
  it('selects, drops and removes local files without uploading them', async () => {
    const wrapper = open()
    const input = wrapper.get<HTMLInputElement>('input[type="file"]')
    Object.defineProperty(input.element, 'files', {
      value: [new File(['result'], 'results.pdf')],
      configurable: true,
    })
    await input.trigger('change')
    await wrapper
      .get('.verification-dropzone')
      .trigger('drop', { dataTransfer: { files: [new File(['a,b'], 'comparison.csv')] } })
    expect(wrapper.findAll('.verification-files li')).toHaveLength(2)
    expect(wrapper.get('.verification-files').text()).toContain('1 KB')
    await wrapper.get('[aria-label="Remove results.pdf"]').trigger('click')
    expect(wrapper.get('.verification-files').text()).not.toContain('results.pdf')
    await wrapper.get('[aria-label="Remove comparison.csv"]').trigger('click')
    await flushPromises()
    expect(wrapper.find('.verification-files').exists()).toBe(false)
    expect(document.activeElement).toBe(wrapper.get('.verification-dropzone').element)
  })
  it('accepts 10 MB files but reports unsupported extensions and oversized files', async () => {
    const wrapper = open()
    const input = wrapper.get<HTMLInputElement>('input[type="file"]')
    const boundary = new File([new Uint8Array(10 * 1024 * 1024)], 'boundary.PDF')
    Object.defineProperty(input.element, 'files', { value: [boundary], configurable: true })
    await input.trigger('change')
    expect(wrapper.get('.verification-files').text()).toContain('boundary.PDF')
    const oversized = new File(['x'], 'large.pdf')
    Object.defineProperty(oversized, 'size', { value: 10 * 1024 * 1024 + 1 })
    Object.defineProperty(input.element, 'files', { value: [oversized], configurable: true })
    await input.trigger('change')
    expect(wrapper.get('[role="alert"]').text()).toContain('at most 10 MB')
    Object.defineProperty(input.element, 'files', {
      value: [new File(['x'], 'unsafe.exe')],
      configurable: true,
    })
    await input.trigger('change')
    expect(wrapper.get('[role="alert"]').text()).toContain('Unsupported files were not added')
    expect(wrapper.findAll('.verification-files li')).toHaveLength(1)
  })
  it.each(['Cancel', 'Close Verify resolution', 'View full issue details', 'Escape', 'backdrop'])(
    'discards via %s',
    async (action) => {
      const wrapper = open()
      if (action === 'Escape') await wrapper.get('dialog').trigger('keydown', { key: 'Escape' })
      else if (action === 'backdrop') await wrapper.get('dialog').trigger('click')
      else if (action === 'Close Verify resolution')
        await wrapper.get('.tag-icon-button').trigger('click')
      else
        await wrapper
          .findAll('button')
          .find((button) => button.text() === action)!
          .trigger('click')
      expect(wrapper.emitted('close')).toHaveLength(1)
      expect(completeIssueVerification).not.toHaveBeenCalled()
    },
  )
  it('sends comments, method and evidence together while retaining the reviewed version', async () => {
    const wrapper = open()
    await wrapper.get('#resolution-summary').setValue('Corrected identifier mappings.')
    await chooseSelectOption(wrapper, 'verification-method', 'Business validation')
    await wrapper.get('#verification-notes').setValue('Business totals agree.')
    await wrapper.get('#verification-comments').setValue('Reviewed with the owner.')
    const file = new File(['a,b'], 'verification.csv')
    await wrapper.get('.verification-dropzone').trigger('drop', { dataTransfer: { files: [file] } })
    await wrapper.setProps({ issue: { ...issue, version: 99 } })
    await wrapper.get('form').trigger('submit')
    await flushPromises()
    expect(completeIssueVerification).toHaveBeenCalledExactlyOnceWith(
      15,
      {
        expected_version: 8,
        verification_result: 'PASSED',
        verification_method: 'BUSINESS_VALIDATION',
        resolution_summary: 'Corrected identifier mappings.',
        verification_notes: 'Business totals agree.',
        verification_comments: 'Reviewed with the owner.',
      },
      [file],
    )
  })
  it('preserves the draft for retry after a storage failure', async () => {
    vi.mocked(completeIssueVerification).mockRejectedValueOnce(
      new ApiError('Storage unavailable', 503),
    )
    const wrapper = open()
    await wrapper.get('#resolution-summary').setValue('Corrected identifier mappings.')
    await wrapper.get('#verification-notes').setValue('Reviewed records agree.')
    await wrapper.get('form').trigger('submit')
    await flushPromises()
    expect(wrapper.get('[role="alert"]').text()).toBe('Storage unavailable')
    expect(wrapper.get('#verification-notes').element).toHaveProperty(
      'value',
      'Reviewed records agree.',
    )
    expect(wrapper.emitted('completed')).toBeUndefined()
    await wrapper.get('form').trigger('submit')
    await flushPromises()
    expect(completeIssueVerification).toHaveBeenCalledTimes(2)
    expect(wrapper.emitted('completed')).toHaveLength(1)
  })
  it('blocks dismissal and duplicate submissions while saving, then requires reload on conflict', async () => {
    let reject!: (error: Error) => void
    vi.mocked(completeIssueVerification).mockReturnValue(
      new Promise((_resolve, fail) => {
        reject = fail
      }),
    )
    const wrapper = open()
    await wrapper.get('#resolution-summary').setValue('Corrected identifier mappings.')
    await wrapper.get('#verification-notes').setValue('Reviewed records agree.')
    await wrapper.get('form').trigger('submit')
    expect(wrapper.get('.verification-primary').text()).toBe('Saving…')
    expect(wrapper.get('#verification-notes').attributes('disabled')).toBeDefined()
    await wrapper.get('form').trigger('submit')
    await wrapper.get('dialog').trigger('keydown', { key: 'Escape' })
    expect(wrapper.emitted('close')).toBeUndefined()
    expect(completeIssueVerification).toHaveBeenCalledTimes(1)
    reject(new ApiError('Changed', 409))
    await flushPromises()
    expect(wrapper.get('[role="alert"]').text()).toContain('Cancel and reload')
    await wrapper.get('form').trigger('submit')
    expect(completeIssueVerification).toHaveBeenCalledTimes(1)
    await wrapper
      .findAll('button')
      .find((button) => button.text() === 'Cancel')!
      .trigger('click')
    expect(wrapper.emitted('close')).toHaveLength(1)
  })
  it('enforces count, empty-file and total-byte limits before upload', async () => {
    const wrapper = open()
    const drop = (files: File[]) =>
      wrapper.get('.verification-dropzone').trigger('drop', { dataTransfer: { files } })
    await drop([new File([], 'empty.csv')])
    expect(wrapper.get('[role="alert"]').text()).toContain('cannot be empty')
    await drop(Array.from({ length: 6 }, (_value, index) => new File(['x'], `${index}.csv`)))
    expect(wrapper.findAll('.verification-files li')).toHaveLength(5)
    expect(wrapper.get('[role="alert"]').text()).toContain('at most 5')
    for (let index = 0; index < 5; index++)
      await wrapper.get(`[aria-label="Remove ${index}.csv"]`).trigger('click')
    const large = ['one.pdf', 'two.pdf'].map((name) => {
      const file = new File(['x'], name)
      Object.defineProperty(file, 'size', { value: 10 * 1024 * 1024 })
      return file
    })
    await drop([...large, new File(['x'], 'extra.csv')])
    expect(wrapper.findAll('.verification-files li')).toHaveLength(2)
    expect(wrapper.get('[role="alert"]').text()).toContain('20 MB in total')
  })
})
