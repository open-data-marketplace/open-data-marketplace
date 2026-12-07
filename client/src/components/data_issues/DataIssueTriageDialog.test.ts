import { enableAutoUnmount, flushPromises, mount } from '@vue/test-utils'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import type { IssueDetail } from '../../services/generated/issue_detail'
import type { ActionRead } from '../../services/generated/action_read'
import { chooseSelectOption } from '../../testUtils'
import * as api from '../../services/dataIssues'
import { ApiError } from '../../services/auth'
import DataIssueTriageDialog from './DataIssueTriageDialog.vue'
import DataIssueDetail from './DataIssueDetail.vue'

vi.mock('../../services/dataIssues', async (original) => ({
  ...(await original<typeof import('../../services/dataIssues')>()),
  getIssue: vi.fn(),
  getIssueActions: vi.fn(async () => []),
  getIssueEvidence: vi.fn(async () => []),
  getIssueExternalLinks: vi.fn(async () => []),
  getIssueEvents: vi.fn(async () => ({ items: [], next_cursor: null })),
  runIssueCommand: vi.fn(),
  patchIssue: vi.fn(),
  patchIssuePlanning: vi.fn(),
  createIssueEvidence: vi.fn(),
  completeIssueTriage: vi.fn(),
  getIssues: vi.fn(),
  getIssueAssignmentCandidates: vi.fn(async () => []),
}))
vi.mock('../../services/auth', async (original) => ({
  ...(await original<typeof import('../../services/auth')>()),
  getUserIdentities: vi.fn(async () => []),
}))
enableAutoUnmount(afterEach)

function issue(): IssueDetail {
  return {
    id: 15,
    reference: 'DI-15',
    title: 'Review recovery allocation',
    category: 'QUALITY',
    status: 'NEW',
    closure_outcome: null,
    severity: 'medium',
    priority: 'medium',
    owner: null,
    data_domain: { id: 7, name: 'Reinsurance' },
    primary_subject: {
      id: 10,
      role: 'PRIMARY',
      subject_type: 'data_product',
      subject_id: 20,
      name: 'Reinsurance Premiums & Recoveries',
    },
    target_at: null,
    created_at: '2026-10-27T16:32:00Z',
    updated_at: '2026-10-27T16:32:00Z',
    blocked: false,
    overdue: false,
    version: 1,
    allowed_actions: ['start_triage'],
    description: 'Insufficient time to validate recovery allocation before analysis.',
    expected_state: 'Agree the cession definitions and reconcile treaty identifiers.',
    business_impact: 'Reinsurance analysis is delayed.',
    reporter: { id: 5, name: 'Louis Garnier' },
    suggested_assignee_id: 8,
    origin: 'MANUAL',
    root_cause: null,
    acceptance_criteria: null,
    resolution_summary: null,
    blocked_reason: null,
    verified_at: null,
    closed_at: null,
    duplicate_of_id: null,
    risk_acceptance_rationale: null,
    risk_review_at: null,
    subjects: [],
  }
}
function openDialog(current = issue()) {
  return mount(DataIssueTriageDialog, {
    attachTo: document.body,
    props: { issue: current, suggestedPerson: 'Emma Laurent' },
  })
}
beforeEach(() => {
  vi.clearAllMocks()
  vi.mocked(api.completeIssueTriage).mockResolvedValue({
    ...issue(),
    status: 'TRIAGE',
    version: 3,
    allowed_actions: ['plan'],
  })
  vi.mocked(api.getIssues).mockResolvedValue({
    items: [{ ...issue(), id: 55, reference: 'DI-55', title: 'Reinsurance allocation mismatch' }],
    total: 1,
    offset: 0,
    limit: 25,
  })
})

describe('single-form triage completion', () => {
  it('prefills the loaded issue without inventing a quality subtype or changing the source', async () => {
    const current = issue()
    const wrapper = openDialog(current)
    expect(wrapper.get('#triage-description').element).toHaveProperty('value', current.description)
    expect(wrapper.get('#triage-observed').element).toHaveProperty('value', current.description)
    expect(wrapper.get('#triage-expected').element).toHaveProperty('value', current.expected_state)
    expect(wrapper.get('#triage-impact').element).toHaveProperty('value', current.business_impact)
    expect(wrapper.get('#triage-type').text()).toContain('Select an option')
    expect(wrapper.get('#triage-domain').text()).toContain('Reinsurance')
    expect(wrapper.get('#triage-entity').text()).toContain('Reinsurance Premiums')
    expect(wrapper.get('#triage-person').text()).toContain('Emma Laurent')
    expect(wrapper.get('#triage-severity').text()).toContain('Medium')
    expect(wrapper.get('.triage-summary').text()).toContain('Louis Garnier')
    expect(wrapper.get('.triage-summary').text()).toContain('Quality')
    expect(wrapper.find('[aria-current="step"]').exists()).toBe(false)
    await wrapper.get('#triage-description').setValue('Changed locally')
    expect(wrapper.get('#triage-description-count').text()).toBe('15 / 500')
    for (const field of ['description', 'observed', 'expected', 'impact']) {
      expect(wrapper.get(`#triage-${field}`).attributes('maxlength')).toBe('500')
    }
    expect(current.description).toBe(issue().description)
  })
  it('reveals conditional controls and searches authorized real issues', async () => {
    const wrapper = openDialog()
    expect(wrapper.find('#triage-other-type').exists()).toBe(false)
    expect(wrapper.find('#triage-related').exists()).toBe(false)
    await chooseSelectOption(wrapper, 'triage-quality', 'No')
    expect(wrapper.find('#triage-other-type').exists()).toBe(true)
    await chooseSelectOption(wrapper, 'triage-new', 'No, related')
    await wrapper.get('#triage-related').trigger('click')
    const search = document.querySelector<HTMLInputElement>(
      'input[placeholder="Search for an issue"]',
    )
    expect(search).not.toBeNull()
    search!.value = 'allocation'
    search!.dispatchEvent(new Event('input', { bubbles: true }))
    await vi.waitFor(() =>
      expect(document.querySelectorAll('#triage-related-listbox [role="option"]')).toHaveLength(1),
    )
    const options = document.querySelectorAll('#triage-related-listbox [role="option"]')
    expect(options).toHaveLength(1)
    expect(options[0].textContent).toContain('DI-55')
    ;(options[0] as HTMLElement).click()
    await flushPromises()
    expect(wrapper.get('#triage-related').text()).toContain('Reinsurance allocation mismatch')
    expect(api.getIssues).toHaveBeenCalledWith(expect.objectContaining({ search: 'allocation' }))
    await chooseSelectOption(wrapper, 'triage-new', 'Yes, new issue')
    expect(wrapper.find('#triage-related').exists()).toBe(false)
  })
  it('does not upload evidence until completion, reports unsupported files and allows removal', async () => {
    const wrapper = openDialog()
    const transfer = {
      files: [new File(['evidence'], 'recovery.csv'), new File(['invalid'], 'script.exe')],
    }
    await wrapper.get('.triage-dropzone').trigger('drop', { dataTransfer: transfer })
    expect(wrapper.get('.triage-files').text()).toContain('recovery.csv')
    expect(wrapper.get('[role="alert"]').text()).toContain('Unsupported files were not added')
    await wrapper.get('[aria-label="Remove recovery.csv"]').trigger('click')
    expect(wrapper.find('.triage-files').exists()).toBe(false)
    expect(api.createIssueEvidence).not.toHaveBeenCalled()
    expect(api.completeIssueTriage).not.toHaveBeenCalled()
  })
  it('validates required fields and submits one versioned completion command', async () => {
    const wrapper = openDialog()
    await wrapper.get('form').trigger('submit')
    expect(wrapper.emitted('completed')).toBeUndefined()
    expect(api.completeIssueTriage).not.toHaveBeenCalled()
    expect(wrapper.get('#triage-type').attributes('aria-invalid')).toBe('true')
    await chooseSelectOption(wrapper, 'triage-type', 'Data completeness')
    await wrapper.get('form').trigger('submit')
    await flushPromises()
    expect(wrapper.emitted('completed')).toHaveLength(1)
    expect(api.completeIssueTriage).toHaveBeenCalledWith(
      15,
      expect.objectContaining({
        expected_version: 1,
        category: 'QUALITY',
        quality_dimension: 'COMPLETENESS',
        non_quality_issue_type: null,
        related_issue_id: null,
        affected_subject: { subject_type: 'data_product', subject_id: 20, role: 'AFFECTED' },
        suggested_assignee_id: 8,
      }),
      [],
    )
    expect(api.runIssueCommand).not.toHaveBeenCalled()
    expect(api.patchIssue).not.toHaveBeenCalled()
  })
  it.each(['Cancel', 'Close Start triage', 'View full issue details', 'Discard changes'])(
    '%s discards without saving',
    async (name) => {
      const wrapper = openDialog()
      const button = wrapper
        .findAll('button')
        .find((item) => item.attributes('aria-label') === name || item.text() === name)
      await button!.trigger('click')
      expect(wrapper.emitted('close')).toHaveLength(1)
      expect(wrapper.emitted('completed')).toBeUndefined()
      expect(api.completeIssueTriage).not.toHaveBeenCalled()
    },
  )
  it('closes on Escape without saving', async () => {
    const wrapper = openDialog()
    await wrapper.get('dialog').trigger('keydown', { key: 'Escape' })
    expect(wrapper.emitted('close')).toHaveLength(1)
    await wrapper.get('dialog').trigger('cancel')
    expect(wrapper.emitted('close')).toHaveLength(2)
    expect(api.completeIssueTriage).not.toHaveBeenCalled()
  })
  it('lets Escape dismiss an open picker without closing the form', async () => {
    const wrapper = openDialog()
    await wrapper.get('#triage-type').trigger('click')
    await wrapper.get('#triage-type').trigger('keydown', { key: 'Escape' })
    expect(wrapper.emitted('close')).toBeUndefined()
    expect(wrapper.get('#triage-type').attributes('aria-expanded')).toBe('false')
  })
  it('allows missing optional context and does not fabricate an affected entity', () => {
    const current = {
      ...issue(),
      primary_subject: null,
      suggested_assignee_id: null,
      reporter: null,
    }
    const wrapper = openDialog(current)
    expect(wrapper.get('#triage-entity').text()).toContain('Select an option')
    expect(wrapper.get('#triage-person').text()).toContain('No suggestion')
    expect(wrapper.get('.triage-summary').text()).toContain('Not available')
  })
  it('prefers an affected product when the primary subject is the routing domain', () => {
    const current = issue()
    current.subjects = [current.primary_subject!]
    current.primary_subject = {
      id: 11,
      role: 'PRIMARY',
      subject_type: 'data_domain',
      subject_id: current.data_domain.id,
      name: current.data_domain.name,
    }
    const wrapper = openDialog(current)
    expect(wrapper.get('#triage-entity').text()).toContain('Reinsurance Premiums & Recoveries')
  })
  it('stores the non-quality subtype, related issue and selected evidence', async () => {
    const wrapper = openDialog({ ...issue(), category: 'ACCESS' })
    await chooseSelectOption(wrapper, 'triage-type', 'Data completeness')
    await chooseSelectOption(wrapper, 'triage-other-type', 'Access problem')
    await chooseSelectOption(wrapper, 'triage-new', 'No, related')
    await chooseSelectOption(wrapper, 'triage-related', 'DI-55')
    const file = new File(['policy,observed\n1,2'], 'policies.csv', { type: 'text/csv' })
    await wrapper.get('.triage-dropzone').trigger('drop', { dataTransfer: { files: [file] } })
    await wrapper.get('form').trigger('submit')
    await flushPromises()
    expect(api.completeIssueTriage).toHaveBeenCalledWith(
      15,
      expect.objectContaining({
        category: 'ACCESS',
        non_quality_issue_type: 'ACCESS',
        related_issue_id: 55,
        observed_outcome: issue().description,
        data_domain_id: 7,
        affected_data_domain_id: 7,
      }),
      [file],
    )
  })
  it('retains the draft and files on failure and blocks stale resubmission', async () => {
    vi.mocked(api.completeIssueTriage).mockRejectedValue(new ApiError('Changed', 409))
    const wrapper = openDialog()
    await chooseSelectOption(wrapper, 'triage-type', 'Data accuracy')
    await wrapper.get('#triage-observed').setValue('Reviewed observation')
    await wrapper.get('.triage-dropzone').trigger('drop', {
      dataTransfer: { files: [new File(['a,b'], 'policies.csv')] },
    })
    await wrapper.get('form').trigger('submit')
    await flushPromises()
    expect(wrapper.get('[role="alert"]').text()).toContain('Discard changes and reload')
    expect(wrapper.get('#triage-observed').element).toHaveProperty('value', 'Reviewed observation')
    expect(wrapper.get('.triage-files').text()).toContain('policies.csv')
    expect(wrapper.get('button[type="submit"]').attributes('disabled')).toBeDefined()
    expect(wrapper.emitted('completed')).toBeUndefined()
  })
  it('prevents duplicate submissions and discard while completion is pending', async () => {
    let resolve!: (value: IssueDetail) => void
    vi.mocked(api.completeIssueTriage).mockReturnValue(
      new Promise((done) => {
        resolve = done
      }),
    )
    const wrapper = openDialog()
    await chooseSelectOption(wrapper, 'triage-type', 'Data accuracy')
    await wrapper.get('form').trigger('submit')
    await wrapper.get('form').trigger('submit')
    await wrapper.get('dialog').trigger('keydown', { key: 'Escape' })
    expect(api.completeIssueTriage).toHaveBeenCalledTimes(1)
    expect(wrapper.emitted('close')).toBeUndefined()
    resolve({ ...issue(), status: 'TRIAGE' })
    await flushPromises()
    expect(wrapper.emitted('completed')).toHaveLength(1)
  })
})

describe('issue detail triage entry point', () => {
  const action: ActionRead = {
    id: 1,
    issue_id: 15,
    title: 'Reconcile treaty identifiers',
    description: 'Validate recovery allocation.',
    assigned_to_id: null,
    application_domain_id: null,
    status: 'TODO',
    target_at: null,
    completed_at: null,
    completion_summary: null,
    cancellation_reason: null,
    version: 1,
  }
  function openDetail(status: string, allowedActions: string[]) {
    vi.mocked(api.getIssue).mockResolvedValue({
      ...issue(),
      status,
      allowed_actions: allowedActions,
    })
    return mount(DataIssueDetail, {
      props: { issueId: 15 },
      global: {
        stubs: {
          CommentsSection: true,
          DataIssueLifecycle: true,
          DataIssueRevisions: true,
        },
      },
    })
  }
  it('keeps triage planning summaries read-only without removing assessment or suggestion editing', async () => {
    const wrapper = openDetail('TRIAGE', ['plan', 'assign', 'edit_planning', 'edit'])
    await flushPromises()
    const planning = wrapper.get('[aria-labelledby="issue-planning-title"]')
    expect(planning.findAll('button')).toHaveLength(0)
    expect(planning.text()).toContain('Priority')
    expect(planning.text()).toContain('Target date')
    expect(planning.text()).not.toContain('Severity')
    const accountability = wrapper.get('[aria-labelledby="issue-accountability-title"]')
    expect(accountability.findAll('button').map((button) => button.text())).toEqual([
      'Edit suggestion',
    ])
    expect(wrapper.get('[aria-labelledby="issue-problem-title"] button').text()).toBe('Edit')
    const assessment = wrapper.get('[aria-labelledby="issue-analysis-title"]')
    expect(assessment.text()).toContain('Severity')
    expect(assessment.findAll('button').map((button) => button.text())).toEqual([
      'Edit',
      'Edit severity',
    ])
  })
  it('saves triage severity without changing owner, priority, target date or stage', async () => {
    const wrapper = openDetail('TRIAGE', ['plan', 'edit_planning'])
    vi.mocked(api.patchIssuePlanning).mockResolvedValueOnce({
      ...issue(),
      status: 'TRIAGE',
      severity: 'high',
      version: 2,
      allowed_actions: ['plan', 'edit_planning'],
    })
    await flushPromises()
    await wrapper
      .get('[aria-labelledby="issue-analysis-title"] .issue-field-followup button')
      .trigger('click')
    await wrapper.get('.issue-edit-form select').setValue('high')
    expect(wrapper.findAll('.issue-edit-form select')).toHaveLength(1)
    await wrapper.get('.issue-edit-form').trigger('submit')
    await flushPromises()
    expect(api.patchIssuePlanning).toHaveBeenCalledWith(15, {
      expected_version: 1,
      severity: 'high',
    })
    expect(api.runIssueCommand).not.toHaveBeenCalled()
    expect(wrapper.get('[aria-labelledby="issue-analysis-title"] .issue-pill').text()).toBe('High')
    expect(wrapper.text()).toContain('Start planning')
  })
  it('keeps severity read-only without scheduling permission', async () => {
    const wrapper = openDetail('TRIAGE', ['plan', 'edit'])
    await flushPromises()
    const assessment = wrapper.get('[aria-labelledby="issue-analysis-title"]')
    expect(assessment.text()).toContain('Severity')
    expect(assessment.text()).not.toContain('Edit severity')
  })
  it.each(['NEW', 'PLANNED', 'IN_PROGRESS'])(
    'retains the separate editors outside Triage in %s',
    async (status) => {
      const wrapper = openDetail(status, ['assign', 'edit_planning'])
      await flushPromises()
      expect(wrapper.get('[aria-labelledby="issue-accountability-title"] button').text()).toBe(
        'Edit',
      )
      expect(wrapper.get('[aria-labelledby="issue-planning-title"] button').text()).toBe('Edit')
      expect(wrapper.get('[aria-labelledby="issue-planning-title"]').text()).toContain('Severity')
      expect(wrapper.get('[aria-labelledby="issue-analysis-title"]').text()).not.toContain(
        'Severity',
      )
    },
  )
  it.each(['NEW', 'TRIAGE'])('hides empty remediation before planning in %s', async (status) => {
    vi.mocked(api.getIssueActions).mockResolvedValueOnce([])
    const wrapper = openDetail(status, ['start_triage', 'plan', 'manage_actions'])
    await flushPromises()
    expect(wrapper.find('[aria-labelledby="issue-actions-title"]').exists()).toBe(false)
    expect(wrapper.text()).toContain(status === 'NEW' ? 'Start triage' : 'Start planning')
  })
  it.each(['NEW', 'TRIAGE'])('keeps existing remediation read-only in %s', async (status) => {
    vi.mocked(api.getIssueActions).mockResolvedValueOnce([action])
    const wrapper = openDetail(status, ['plan', 'manage_actions'])
    await flushPromises()
    const panel = wrapper.get('[aria-labelledby="issue-actions-title"]')
    expect(panel.text()).toContain(action.title)
    expect(panel.findAll('button')).toHaveLength(0)
  })
  it.each([
    ['PLANNED', ['manage_actions'], 2],
    ['IN_PROGRESS', ['manage_actions'], 2],
    ['VERIFICATION', [], 0],
    ['CLOSED', [], 0],
  ])(
    'preserves action controls and permissions in %s',
    async (status, allowedActions, controls) => {
      vi.mocked(api.getIssueActions).mockResolvedValueOnce([action])
      const wrapper = openDetail(status, allowedActions)
      await flushPromises()
      const panel = wrapper.get('[aria-labelledby="issue-actions-title"]')
      expect(panel.text()).toContain(action.title)
      expect(panel.findAll('button')).toHaveLength(controls)
    },
  )
  it('keeps a failed actions read visible during triage and retries without an empty placeholder', async () => {
    vi.mocked(api.getIssueActions)
      .mockRejectedValueOnce(new Error('Unavailable'))
      .mockResolvedValueOnce([])
    const wrapper = openDetail('TRIAGE', ['plan', 'manage_actions'])
    await flushPromises()
    const panel = wrapper.get('[aria-labelledby="issue-actions-title"]')
    expect(panel.get('[role="alert"]').text()).toContain('Could not load remediation actions.')
    expect(panel.find('.issue-empty').exists()).toBe(false)
    await panel.get('button').trigger('click')
    await flushPromises()
    expect(wrapper.find('[aria-labelledby="issue-actions-title"]').exists()).toBe(false)
  })
  it('retains delivery-link errors even when triage has no actions', async () => {
    vi.mocked(api.getIssueExternalLinks).mockRejectedValueOnce(new Error('Unavailable'))
    const wrapper = openDetail('TRIAGE', ['plan', 'manage_actions'])
    await flushPromises()
    const panel = wrapper.get('[aria-labelledby="issue-actions-title"]')
    expect(panel.get('[role="alert"]').text()).toContain('Could not load delivery links.')
    expect(panel.find('.issue-empty').exists()).toBe(false)
  })
  it('retains the empty panel after planning', async () => {
    vi.mocked(api.getIssueActions).mockResolvedValueOnce([])
    const wrapper = openDetail('PLANNED', ['manage_actions'])
    await flushPromises()
    const panel = wrapper.get('[aria-labelledby="issue-actions-title"]')
    expect(panel.find('.issue-empty').exists()).toBe(true)
    expect(panel.get('button').text()).toBe('Add action')
  })
  it('opens the form instead of the transition command and discards drafts on reopen', async () => {
    vi.mocked(api.getIssue).mockResolvedValue(issue())
    const wrapper = mount(DataIssueDetail, {
      attachTo: document.body,
      props: { issueId: 15 },
      global: {
        stubs: {
          CommentsSection: true,
          EntityHero: true,
          DataIssueLifecycle: true,
          DataIssueRevisions: true,
        },
      },
    })
    await flushPromises()
    const start = () => wrapper.findAll('button').find((button) => button.text() === 'Start triage')
    await start()!.trigger('click')
    expect(wrapper.findComponent(DataIssueTriageDialog).exists()).toBe(true)
    await wrapper.get('#triage-description').setValue('A temporary draft')
    await wrapper.findComponent(DataIssueTriageDialog).vm.$emit('close')
    await flushPromises()
    expect(wrapper.findComponent(DataIssueTriageDialog).exists()).toBe(false)
    await start()!.trigger('click')
    expect(wrapper.get('#triage-description').element).toHaveProperty('value', issue().description)
    expect(api.runIssueCommand).not.toHaveBeenCalled()
    expect(api.patchIssue).not.toHaveBeenCalled()
    expect(api.patchIssuePlanning).not.toHaveBeenCalled()
  })
  it('refreshes the saved issue and shows Start planning after completion', async () => {
    vi.mocked(api.getIssue).mockResolvedValue(issue())
    const wrapper = mount(DataIssueDetail, {
      attachTo: document.body,
      props: { issueId: 15 },
      global: {
        stubs: {
          CommentsSection: true,
          EntityHero: true,
          DataIssueLifecycle: true,
          DataIssueRevisions: true,
        },
      },
    })
    await flushPromises()
    await wrapper
      .findAll('button')
      .find((button) => button.text() === 'Start triage')!
      .trigger('click')
    await wrapper.findComponent(DataIssueTriageDialog).vm.$emit('completed', {
      ...issue(),
      status: 'TRIAGE',
      version: 3,
      allowed_actions: ['plan'],
    })
    await flushPromises()
    expect(wrapper.findComponent(DataIssueTriageDialog).exists()).toBe(false)
    expect(wrapper.text()).toContain('Start planning')
    expect(wrapper.text()).not.toContain('Start triage')
    expect(wrapper.text()).toContain('Triage completed.')
  })
})
