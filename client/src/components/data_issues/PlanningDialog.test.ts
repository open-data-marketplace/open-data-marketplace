import { enableAutoUnmount, flushPromises, mount } from '@vue/test-utils'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import type { IssueDetail } from '../../services/generated/issue_detail'
import type { EventRead } from '../../services/generated/event_read'
import type { ActionRead } from '../../services/generated/action_read'
import * as api from '../../services/dataIssues'
import { chooseSelectOption } from '../../testUtils'
import PlanningDialog from './PlanningDialog.vue'
import InProgressDialog from './InProgressDialog.vue'
import VerificationDialog from './VerificationDialog.vue'
import DataIssueDetail from './DataIssueDetail.vue'
import { ApiError } from '../../services/auth'

vi.mock('../../services/dataIssues', async (original) => ({
  ...(await original<typeof import('../../services/dataIssues')>()),
  getIssue: vi.fn(),
  getIssueActions: vi.fn(async () => []),
  getIssueEvidence: vi.fn(async () => []),
  getIssueExternalLinks: vi.fn(async () => []),
  getIssueEvents: vi.fn(async () => ({ items: [], next_cursor: null })),
  getIssueAssignmentCandidates: vi.fn(),
  runIssueCommand: vi.fn(),
  patchIssue: vi.fn(),
  patchIssuePlanning: vi.fn(),
  createIssueAction: vi.fn(),
  patchIssueAction: vi.fn(),
  completeIssuePlanning: vi.fn(),
  suggestIssueActions: vi.fn(),
  startIssueRemediation: vi.fn(),
  completeIssueVerification: vi.fn(),
}))
vi.mock('../../services/auth', async (original) => ({
  ...(await original<typeof import('../../services/auth')>()),
  getUserIdentities: vi.fn(async () => []),
}))
enableAutoUnmount(afterEach)
afterEach(() => vi.unstubAllGlobals())
beforeEach(() => {
  vi.clearAllMocks()
  vi.stubGlobal('fetch', vi.fn())
  vi.mocked(api.completeIssuePlanning).mockResolvedValue({
    ...issue(),
    status: 'PLANNED',
    version: 6,
    allowed_actions: ['start'],
  })
  vi.mocked(api.suggestIssueActions).mockResolvedValue({
    actions: [
      {
        title: 'Review the applicable rule',
        assigned_to_id: 8,
        assigned_to_name: 'Emma Laurent',
        estimated_working_days: 1,
        target_date: '2026-11-16',
      },
      {
        title: 'Correct the transformation',
        assigned_to_id: 12,
        assigned_to_name: 'New proposed owner',
        estimated_working_days: 3,
        target_date: '2026-11-18',
      },
      {
        title: 'Validate the result',
        assigned_to_id: null,
        assigned_to_name: null,
        estimated_working_days: 5,
        target_date: '2026-11-20',
      },
    ],
  })
})

function issue(): IssueDetail {
  return {
    id: 15,
    reference: 'DI-15',
    title: 'Review recovery allocation',
    category: 'PRODUCT_CONTRACT',
    status: 'TRIAGE',
    closure_outcome: null,
    severity: 'medium',
    priority: 'high',
    owner: null,
    data_domain: { id: 7, name: 'Reinsurance' },
    primary_subject: {
      id: 10,
      role: 'PRIMARY',
      subject_type: 'data_product',
      subject_id: 20,
      name: 'Reinsurance Premiums & Recoveries',
    },
    target_at: '2026-11-24T12:00:00Z',
    created_at: '2026-10-27T16:32:00Z',
    updated_at: '2026-10-29T10:14:00Z',
    blocked: false,
    overdue: false,
    version: 4,
    allowed_actions: ['plan'],
    description: 'Recovery allocation needs review',
    expected_state: 'Recovery records agree',
    business_impact: 'Reinsurance analysis is delayed',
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
const triageEvent: EventRead = {
  id: 2,
  event_type: 'TRIAGE_COMPLETED',
  previous_value: null,
  new_value: { status: 'TRIAGE' },
  actor_kind: 'user',
  actor_id: 8,
  actor_name: 'Emma Laurent',
  occurred_at: '2026-10-29T10:14:00Z',
  reason: null,
}
function open(current = issue(), existingActions?: ActionRead[]) {
  return mount(PlanningDialog, {
    attachTo: document.body,
    props: {
      issue: current,
      people: { 8: 'Emma Laurent', 5: 'Louis Garnier' },
      triageEvent,
      existingActions,
    },
  })
}
function expectNoWrites() {
  expect(api.completeIssueVerification).not.toHaveBeenCalled()
  expect(api.startIssueRemediation).not.toHaveBeenCalled()
  expect(api.completeIssuePlanning).not.toHaveBeenCalled()
  expect(api.runIssueCommand).not.toHaveBeenCalled()
  expect(api.patchIssue).not.toHaveBeenCalled()
  expect(api.patchIssuePlanning).not.toHaveBeenCalled()
  expect(api.createIssueAction).not.toHaveBeenCalled()
  expect(api.getIssueAssignmentCandidates).not.toHaveBeenCalled()
  expect(fetch).not.toHaveBeenCalled()
}

describe('PlanningDialog completion', () => {
  const generateButton = (wrapper: ReturnType<typeof open>) =>
    wrapper.findAll('button').find((button) => button.text() === 'Generate actions with AI')!

  it('replaces starter drafts with editable AI actions without sending issue text or saving', async () => {
    const wrapper = open()
    await generateButton(wrapper).trigger('click')
    await flushPromises()
    expect(api.suggestIssueActions).toHaveBeenCalledWith(
      15,
      { expected_version: 4 },
      expect.any(AbortSignal),
    )
    expect(
      wrapper
        .findAll<HTMLInputElement>('.planning-action-row input')
        .map((input) => input.element.value),
    ).toEqual(['Review the applicable rule', 'Correct the transformation', 'Validate the result'])
    expect(wrapper.get('[role="status"]').text()).toContain('3 AI suggestions')
    expect(wrapper.get('#planning-action-owner-3').text()).toContain('Emma Laurent')
    expect(wrapper.get('#planning-action-owner-4').text()).toContain('New proposed owner')
    expect(wrapper.get('#planning-action-owner-5').text()).toContain('Unassigned')
    expect(wrapper.get('#planning-action-target-3').text()).toContain('16')
    expect(wrapper.get('#planning-action-target-4').text()).toContain('18')
    expectNoWrites()
    await wrapper.get('#planning-action-3').setValue('Reviewed rule investigation')
    await wrapper.get('form').trigger('submit')
    await flushPromises()
    expect(api.completeIssuePlanning).toHaveBeenCalledWith(
      15,
      expect.objectContaining({
        actions: [
          {
            id: null,
            title: 'Reviewed rule investigation',
            assigned_to_id: 8,
            assigned_team_name: null,
            target_at: api.issueTargetDate('2026-11-16'),
          },
          {
            id: null,
            title: 'Correct the transformation',
            assigned_to_id: 12,
            assigned_team_name: null,
            target_at: api.issueTargetDate('2026-11-18'),
          },
          {
            id: null,
            title: 'Validate the result',
            assigned_to_id: null,
            assigned_team_name: null,
            target_at: api.issueTargetDate('2026-11-20'),
          },
        ],
      }),
    )
  })

  it('keeps saved work and explicit removals when regenerating unsaved actions', async () => {
    const saved: ActionRead = {
      id: 91,
      issue_id: 15,
      title: 'Saved task',
      description: null,
      assigned_to_id: 8,
      assigned_team_name: null,
      application_domain_id: null,
      status: 'TODO',
      target_at: '2026-11-24T08:30:00Z',
      completed_at: null,
      completion_summary: null,
      cancellation_reason: null,
      version: 1,
    }
    const wrapper = open(issue(), [saved, { ...saved, id: 92, title: 'Remove this task' }])
    await wrapper.get('[aria-label="Remove remediation action 2"]').trigger('click')
    await generateButton(wrapper).trigger('click')
    await flushPromises()
    await generateButton(wrapper).trigger('click')
    await flushPromises()
    expect(wrapper.findAll('.planning-action-row')).toHaveLength(4)
    expect(wrapper.get<HTMLInputElement>('#planning-action-1').element.value).toBe('Saved task')
    await wrapper.get('form').trigger('submit')
    await flushPromises()
    expect(api.completeIssuePlanning).toHaveBeenCalledWith(
      15,
      expect.objectContaining({
        removed_action_ids: [92],
        actions: [
          expect.objectContaining({
            id: 91,
            title: 'Saved task',
            assigned_to_id: 8,
            target_at: saved.target_at,
          }),
          ...[
            'Review the applicable rule',
            'Correct the transformation',
            'Validate the result',
          ].map((title) => expect.objectContaining({ id: null, title })),
        ],
      }),
    )
  })

  it('keeps drafts on failure and allows retry', async () => {
    vi.mocked(api.suggestIssueActions).mockRejectedValueOnce(new ApiError('AI is unavailable', 503))
    const wrapper = open()
    await wrapper.get('#planning-action-1').setValue('My unsaved task')
    await generateButton(wrapper).trigger('click')
    await flushPromises()
    expect(wrapper.get('[role="alert"]').text()).toBe('AI is unavailable')
    expect(wrapper.get<HTMLInputElement>('#planning-action-1').element.value).toBe(
      'My unsaved task',
    )
    expect(wrapper.findAll('.planning-action-row')).toHaveLength(2)
    expectNoWrites()
    await generateButton(wrapper).trigger('click')
    await flushPromises()
    expect(wrapper.find('[role="alert"]').exists()).toBe(false)
    expect(wrapper.findAll('.planning-action-row')).toHaveLength(3)
  })

  it('blocks duplicate generation and saving while pending, and aborts on dismissal', async () => {
    let resolve!: (value: Awaited<ReturnType<typeof api.suggestIssueActions>>) => void
    vi.mocked(api.suggestIssueActions).mockReturnValueOnce(
      new Promise((done) => {
        resolve = done
      }),
    )
    const wrapper = open()
    const button = generateButton(wrapper)
    await button.trigger('click')
    expect(button.attributes('disabled')).toBeDefined()
    expect(wrapper.get('[type="submit"]').attributes('disabled')).toBeDefined()
    await button.trigger('click')
    await wrapper.get('form').trigger('submit')
    expect(api.suggestIssueActions).toHaveBeenCalledTimes(1)
    expectNoWrites()
    const signal = vi.mocked(api.suggestIssueActions).mock.calls[0][2]!
    await wrapper
      .findAll('button')
      .find((row) => row.text() === 'Cancel')!
      .trigger('click')
    expect(signal.aborted).toBe(true)
    resolve({
      actions: [
        {
          title: 'Review',
          assigned_to_id: null,
          assigned_to_name: null,
          estimated_working_days: 1,
          target_date: '2026-11-16',
        },
        {
          title: 'Validate',
          assigned_to_id: null,
          assigned_to_name: null,
          estimated_working_days: 2,
          target_date: '2026-11-17',
        },
      ],
    })
    await flushPromises()
    expect(wrapper.findAll('.planning-action-row')).toHaveLength(2)
    expect(wrapper.emitted('close')).toHaveLength(1)
  })

  it('requires reload after a stale-generation response without replacing drafts', async () => {
    vi.mocked(api.suggestIssueActions).mockRejectedValueOnce(new ApiError('Stale issue', 409))
    const wrapper = open()
    await generateButton(wrapper).trigger('click')
    await flushPromises()
    expect(wrapper.get('[role="alert"]').text()).toContain('reload')
    expect(generateButton(wrapper).attributes('disabled')).toBeDefined()
    expect(wrapper.get('[type="submit"]').attributes('disabled')).toBeDefined()
    expect(wrapper.findAll('.planning-action-row')).toHaveLength(2)
    expectNoWrites()
  })

  it('refines a Planned issue without inventing actions or changing saved date instants', async () => {
    const current = {
      ...issue(),
      status: 'PLANNED',
      remediation_approach: 'Agreed approach',
      target_at: '2026-11-24T08:30:00Z',
    }
    const wrapper = open(current, [])
    expect(wrapper.findAll('.planning-action-row')).toHaveLength(0)
    expect(wrapper.text()).toContain('keeping the issue Planned')
    await wrapper.get('#planning-approach').setValue('Refined approach')
    await wrapper.get('form').trigger('submit')
    await flushPromises()
    expect(api.completeIssuePlanning).toHaveBeenCalledWith(
      current.id,
      expect.objectContaining({
        expected_version: current.version,
        remediation_approach: 'Refined approach',
        target_at: current.target_at,
        actions: [],
      }),
    )
  })
  it('uses live issue context, current priority and suggested owner, without mutating intake', async () => {
    const current = issue()
    const wrapper = open(current)
    expect(wrapper.get('h2').text()).toBe('Plan remediation')
    expect(wrapper.get('#planning-domain').text()).toContain('Reinsurance')
    expect(wrapper.get('#planning-owner').text()).toContain('Emma Laurent')
    expect(wrapper.get('#planning-priority').text()).toContain('High')
    expect(wrapper.get('#planning-target').text()).toContain('24')
    expect(wrapper.findAll('.planning-action-row')).toHaveLength(2)
    expect(wrapper.get('.planning-summary').text()).toContain('Louis Garnier')
    expect(wrapper.get('.planning-summary').text()).toContain('Reinsurance Premiums & Recoveries')
    expect(wrapper.get('.planning-triage-by').text()).toBe('by Emma Laurent')
    expect(wrapper.get('.planning-severity').text()).toBe('Medium')
    expect(wrapper.text()).toContain('Save for Planned saves this plan')
    await chooseSelectOption(wrapper, 'planning-priority', 'Critical')
    expect(current.priority).toBe('high')
    expect(wrapper.get('.planning-summary').text()).toContain('High')
    expectNoWrites()
  })
  it('prefers a confirmed owner and affected product when the primary subject is a domain', () => {
    const current = issue()
    current.owner = { id: 12, name: 'Confirmed owner' }
    current.subjects = [current.primary_subject!]
    current.primary_subject = {
      id: 11,
      role: 'PRIMARY',
      subject_type: 'data_domain',
      subject_id: 7,
      name: 'Reinsurance',
    }
    const wrapper = open(current)
    expect(wrapper.get('#planning-owner').text()).toContain('Confirmed owner')
    expect(wrapper.get('.planning-summary').text()).toContain('Reinsurance Premiums & Recoveries')
  })
  it('updates all text counters and shows blockers only while Yes is selected', async () => {
    const wrapper = open()
    await wrapper.get('#planning-approach').setValue('Reviewed approach')
    expect(wrapper.get('#planning-approach-count').text()).toBe('17 / 1000')
    expect(wrapper.find('#planning-blockers').exists()).toBe(false)
    await wrapper.get('input[value="yes"]').setValue()
    await wrapper.get('#planning-blockers').setValue('Await source mapping')
    expect(wrapper.get('#planning-blockers-count').text()).toBe('20 / 1000')
    await wrapper.get('#planning-notes').setValue('Planning context')
    expect(wrapper.get('#planning-notes-count').text()).toBe('16 / 1000')
    for (const id of ['planning-approach', 'planning-blockers', 'planning-notes'])
      expect(wrapper.get(`#${id}`).attributes('maxlength')).toBe('1000')
    await wrapper.get('input[value="no"]').setValue()
    expect(wrapper.find('#planning-blockers').exists()).toBe(false)
    await wrapper.get('input[value="yes"]').setValue()
    expect(wrapper.get('#planning-blockers').element).toHaveProperty(
      'value',
      'Await source mapping',
    )
    expectNoWrites()
  })
  it('adds and removes locally keyed action rows and keeps the remaining owner attached', async () => {
    const wrapper = open()
    await chooseSelectOption(wrapper, 'planning-action-owner-2', 'Emma Laurent')
    await wrapper.get('[aria-label="Remove remediation action 1"]').trigger('click')
    expect(wrapper.find('#planning-action-1').exists()).toBe(false)
    expect(wrapper.get('#planning-action-owner-2').text()).toContain('Emma Laurent')
    await wrapper.get('.planning-add').trigger('click')
    expect(wrapper.findAll('.planning-action-row')).toHaveLength(2)
    expect(document.activeElement).toBe(wrapper.get('#planning-action-3').element)
    await wrapper.get('form').trigger('submit')
    expect(wrapper.get('#planning-action-3').attributes('aria-invalid')).toBe('true')
    expect(wrapper.emitted('completed')).toBeUndefined()
    await wrapper.get('#planning-action-3').setValue('Confirm source mapping')
    await wrapper.get('form').trigger('submit')
    await flushPromises()
    expect(wrapper.emitted('completed')).toHaveLength(1)
    expect(api.completeIssuePlanning).toHaveBeenCalledOnce()
  })
  it('validates required fields, focuses the first error and never sends planning commands', async () => {
    const wrapper = open()
    await wrapper.get('#planning-approach').setValue(' ')
    await chooseSelectOption(wrapper, 'planning-owner', 'Select an owner')
    await wrapper.get('[aria-label="Clear target resolution date"]').trigger('click')
    await wrapper.get('form').trigger('submit')
    expect(wrapper.get('#planning-approach').attributes('aria-invalid')).toBe('true')
    expect(wrapper.get('#planning-owner').attributes('aria-invalid')).toBe('true')
    expect(wrapper.get('#planning-target-error').text()).toContain('Choose a target')
    expect(document.activeElement).toBe(wrapper.get('#planning-approach').element)
    expect(wrapper.emitted('completed')).toBeUndefined()
    expectNoWrites()
  })
  it('chooses and clears local dates while Escape dismisses the picker before the form', async () => {
    const wrapper = open()
    await wrapper.get('#planning-target').trigger('click')
    await flushPromises()
    const day = document.querySelector<HTMLButtonElement>('[data-date="2026-11-25"]')!
    day.click()
    await flushPromises()
    expect(wrapper.get('#planning-target').text()).toContain('25')
    await wrapper.get('#planning-target').trigger('click')
    await flushPromises()
    document.activeElement!.dispatchEvent(
      new KeyboardEvent('keydown', { key: 'Escape', bubbles: true, cancelable: true }),
    )
    await flushPromises()
    expect(document.querySelector('.marketplace-date-field__panel')).toBeNull()
    expect(wrapper.emitted('close')).toBeUndefined()
    await wrapper.get('dialog').trigger('keydown', { key: 'Escape' })
    expect(wrapper.emitted('close')).toHaveLength(1)
    expectNoWrites()
  })
  it('lets an open person picker consume Escape', async () => {
    const wrapper = open()
    await wrapper.get('#planning-owner').trigger('click')
    await wrapper.get('#planning-owner').trigger('keydown', { key: 'Escape' })
    expect(wrapper.get('#planning-owner').attributes('aria-expanded')).toBe('false')
    expect(wrapper.emitted('close')).toBeUndefined()
  })
  it.each(['Discard changes', 'Cancel', 'Close Plan remediation', 'View full issue details'])(
    '%s discards local changes',
    async (name) => {
      const wrapper = open()
      const button = wrapper
        .findAll('button')
        .find((button) => button.text() === name || button.attributes('aria-label') === name)!
      await button.trigger('click')
      expect(wrapper.emitted('close')).toHaveLength(1)
      expect(wrapper.emitted('completed')).toBeUndefined()
      expectNoWrites()
    },
  )
  it('Complete submits every reviewed field and emits the saved issue', async () => {
    const wrapper = open()
    expect(wrapper.get('[type="submit"]').text()).toBe('Save for Planned')
    await chooseSelectOption(wrapper, 'planning-team', 'Data Engineering')
    await wrapper.get('input[value="yes"]').setValue()
    await wrapper.get('#planning-blockers').setValue('Await source mapping')
    await wrapper.get('#planning-notes').setValue('Reviewed with the team')
    await wrapper.get('form').trigger('submit')
    await flushPromises()
    expect(wrapper.emitted('completed')).toHaveLength(1)
    expect(api.completeIssuePlanning).toHaveBeenCalledWith(
      15,
      expect.objectContaining({
        expected_version: 4,
        data_domain_id: 7,
        owner_id: 8,
        responsible_team_name: 'Data Engineering',
        priority: 'high',
        has_dependencies: true,
        dependency_description: 'Await source mapping',
        planning_notes: 'Reviewed with the team',
        target_at: issue().target_at,
        removed_action_ids: [],
        actions: [
          {
            id: null,
            title: 'Correct treaty identifier mapping',
            assigned_to_id: null,
            assigned_team_name: 'Data Engineering',
            target_at: api.issueTargetDate('2026-11-20'),
          },
          {
            id: null,
            title: 'Re-run DQ validation for affected records',
            assigned_to_id: null,
            assigned_team_name: 'Reinsurance Data Stewards',
            target_at: api.issueTargetDate('2026-11-24'),
          },
        ],
      }),
    )
  })

  describe('persisted verification handoff and phase summaries', () => {
    const ready = (): IssueDetail => ({
      ...issue(),
      status: 'IN_PROGRESS',
      resolution_summary: 'Corrected identifiers reconcile to source.',
      allowed_actions: ['submit_for_verification'],
    })
    async function detail(current = ready(), actions: ActionRead[] = []) {
      vi.mocked(api.getIssue).mockResolvedValue(current)
      vi.mocked(api.getIssueActions).mockResolvedValue(actions)
      const wrapper = mount(DataIssueDetail, {
        attachTo: document.body,
        props: { issueId: current.id },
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
      return wrapper
    }
    it('saves one handoff before opening the review and blocks duplicate submissions', async () => {
      const current = ready()
      let finish!: (value: IssueDetail) => void
      vi.mocked(api.runIssueCommand).mockReturnValue(
        new Promise<IssueDetail>((resolve) => {
          finish = resolve
        }),
      )
      const wrapper = await detail(current)
      const trigger = wrapper.findAll('button').find((button) => button.text() === 'Verification')!
      await trigger.trigger('click')
      await trigger.trigger('click')
      expect(api.runIssueCommand).toHaveBeenCalledExactlyOnceWith(15, 'submit-for-verification', {
        expected_version: current.version,
        reason: 'Completed remediation submitted for verification.',
      })
      expect(trigger.attributes('disabled')).toBeDefined()
      expect(wrapper.findComponent(VerificationDialog).exists()).toBe(false)
      finish({
        ...current,
        status: 'VERIFICATION',
        version: 6,
        allowed_actions: ['verify_and_close'],
      })
      await flushPromises()
      expect(wrapper.findComponent(VerificationDialog).props('issue').version).toBe(6)
      expect(wrapper.text()).toContain('Remediation submitted for verification')
      expect(api.getIssueActions).toHaveBeenCalledTimes(2)
      await wrapper.findComponent(VerificationDialog).vm.$emit('close')
      expect(api.runIssueCommand).toHaveBeenCalledTimes(1)
    })
    it('does not offer an unauthorized review to a remediation coordinator', async () => {
      const current = ready()
      vi.mocked(api.runIssueCommand).mockResolvedValue({
        ...current,
        status: 'VERIFICATION',
        allowed_actions: [],
      })
      const wrapper = await detail(current)
      await wrapper
        .findAll('button')
        .find((button) => button.text() === 'Verification')!
        .trigger('click')
      await flushPromises()
      expect(wrapper.findComponent(VerificationDialog).exists()).toBe(false)
      expect(wrapper.text()).toContain('Remediation submitted for verification')
      expect(api.runIssueCommand).toHaveBeenCalledTimes(1)
    })
    it('disables submission until the resolution and action outcomes are ready', async () => {
      const current = { ...ready(), resolution_summary: null }
      const wrapper = await detail(current, [
        {
          id: 1,
          issue_id: 15,
          title: 'Reconcile identifiers',
          description: null,
          assigned_to_id: 8,
          application_domain_id: null,
          status: 'TODO',
          target_at: null,
          completed_at: null,
          completion_summary: null,
          cancellation_reason: null,
          version: 1,
        },
      ])
      const trigger = wrapper.findAll('button').find((button) => button.text() === 'Verification')!
      expect(trigger.attributes('disabled')).toBeDefined()
      expect(wrapper.text()).toContain('Resolution summary missing')
      expect(wrapper.text()).toContain('Open actions remain')
      await trigger.trigger('click')
      expect(api.runIssueCommand).not.toHaveBeenCalled()
    })
    it.each([409, 422, 503])(
      'surfaces a %s handoff failure without opening a review',
      async (status) => {
        vi.mocked(api.runIssueCommand).mockRejectedValue(new ApiError('Handoff rejected', status))
        const wrapper = await detail()
        await wrapper
          .findAll('button')
          .find((button) => button.text() === 'Verification')!
          .trigger('click')
        await flushPromises()
        expect(wrapper.get('[role="alert"]').text()).toContain('Handoff rejected')
        if (status === 409)
          expect(wrapper.get('[role="alert"]').text()).toContain('Reload the issue')
        expect(wrapper.findComponent(VerificationDialog).exists()).toBe(false)
        expect(wrapper.text()).not.toContain('Remediation submitted for verification')
      },
    )
    it('does not open a stale review when a handoff finishes after navigation', async () => {
      let finish!: (value: IssueDetail) => void
      vi.mocked(api.runIssueCommand).mockReturnValue(
        new Promise<IssueDetail>((resolve) => {
          finish = resolve
        }),
      )
      const wrapper = await detail()
      await wrapper
        .findAll('button')
        .find((button) => button.text() === 'Verification')!
        .trigger('click')
      vi.mocked(api.getIssue).mockResolvedValue({ ...issue(), id: 16 })
      await wrapper.setProps({ issueId: 16 })
      await flushPromises()
      finish({ ...ready(), status: 'VERIFICATION', allowed_actions: ['verify_and_close'] })
      await flushPromises()
      expect(wrapper.findComponent(VerificationDialog).exists()).toBe(false)
      expect(wrapper.text()).not.toContain('Remediation submitted for verification')
    })
    it('does not apply an old handoff roster after navigating to another issue', async () => {
      const wrapper = await detail()
      let finish!: (value: ActionRead[]) => void
      vi.mocked(api.getIssueActions)
        .mockReturnValueOnce(
          new Promise<ActionRead[]>((resolve) => {
            finish = resolve
          }),
        )
        .mockResolvedValueOnce([])
      vi.mocked(api.runIssueCommand).mockResolvedValue({
        ...ready(),
        status: 'VERIFICATION',
        allowed_actions: ['verify_and_close'],
      })
      await wrapper
        .findAll('button')
        .find((button) => button.text() === 'Verification')!
        .trigger('click')
      await flushPromises()
      vi.mocked(api.getIssue).mockResolvedValue({ ...issue(), id: 16 })
      await wrapper.setProps({ issueId: 16 })
      await flushPromises()
      finish([
        {
          id: 42,
          issue_id: 15,
          title: 'Previous issue action',
          description: null,
          assigned_to_id: null,
          application_domain_id: null,
          status: 'DONE',
          target_at: null,
          completed_at: null,
          completion_summary: 'Reconciled.',
          cancellation_reason: null,
          version: 1,
        },
      ])
      await flushPromises()
      expect(wrapper.findComponent(VerificationDialog).exists()).toBe(false)
      expect(wrapper.text()).not.toContain('Previous issue action')
    })
    it('keeps the new issue when the previous detail request finishes late', async () => {
      let finish!: (value: IssueDetail) => void
      vi.mocked(api.getIssue).mockReturnValueOnce(
        new Promise<IssueDetail>((resolve) => {
          finish = resolve
        }),
      )
      const wrapper = await detail()
      const next = { ...issue(), id: 16, description: 'A separate portfolio delivery issue.' }
      vi.mocked(api.getIssue).mockResolvedValue(next)
      await wrapper.setProps({ issueId: 16 })
      await flushPromises()
      finish(ready())
      await flushPromises()
      expect(wrapper.text()).toContain(next.description)
      expect(wrapper.text()).not.toContain(ready().description)
      expect(api.getIssueActions).toHaveBeenCalledTimes(1)
    })
    it.each([null, '2026-11-20T12:00:00Z'])(
      'preserves an action target of %s when completing work',
      async (target) => {
        const current = { ...ready(), allowed_actions: ['manage_actions'] }
        const action: ActionRead = {
          id: 1,
          issue_id: 15,
          title: 'Reconcile identifiers',
          description: null,
          assigned_to_id: null,
          application_domain_id: null,
          status: 'TODO',
          target_at: target,
          completed_at: null,
          completion_summary: null,
          cancellation_reason: null,
          version: 1,
        }
        vi.mocked(api.getIssueAssignmentCandidates).mockResolvedValue([])
        const wrapper = await detail(current, [action])
        await wrapper.get('[aria-label="Edit Reconcile identifiers"]').trigger('click')
        await flushPromises()
        const form = wrapper.get('.issue-edit-form')
        expect(form.text()).not.toContain('>')
        expect(form.get('#issue-action-target').text()).toContain(target ? '20' : 'Select date')
        await form.get('select').setValue('DONE')
        await form.findAll('textarea')[1].setValue('Identifiers reconcile to source.')
        await form.trigger('submit')
        await flushPromises()
        expect(api.patchIssueAction).toHaveBeenCalledWith(
          15,
          1,
          expect.objectContaining({
            status: 'DONE',
            target_at: target ? api.issueTargetDate(target.slice(0, 10)) : null,
          }),
        )
      },
    )
    it('retains readable planning and verification fields on the closed issue', async () => {
      const wrapper = await detail({
        ...ready(),
        status: 'CLOSED',
        allowed_actions: ['reopen'],
        remediation_approach: 'Correct source identifier mapping.',
        responsible_team_name: 'Data Engineering',
        has_dependencies: true,
        dependency_description: 'Source mapping approval required.',
        planning_notes: 'Validate with the reporting data steward.',
        verification_result: 'PASSED',
        verification_method: 'DATA_COMPARISON',
        verification_notes: 'The rebuilt extract reconciles to source.',
        verification_comments: 'Business sign-off is recorded.',
        verified_at: '2026-10-29T11:00:00Z',
        closure_outcome: 'REMEDIATED',
      })
      const planning = wrapper.get('[aria-labelledby="issue-planning-title"]')
      for (const text of [
        'Correct source identifier mapping.',
        'Data Engineering',
        'Source mapping approval required.',
        'Validate with the reporting data steward.',
      ])
        expect(planning.text()).toContain(text)
      const verification = wrapper.get('[aria-labelledby="issue-verification-title"]')
      for (const text of [
        'Passed',
        'Data comparison',
        'The rebuilt extract reconciles to source.',
        'Business sign-off is recorded.',
        'Remediated',
      ])
        expect(verification.text()).toContain(text)
      expect(planning.find('button').exists()).toBe(false)
      expect(verification.find('button').exists()).toBe(false)
    })
    it('does not claim the new planning form requires the legacy acceptance field', async () => {
      const wrapper = await detail(issue())
      expect(wrapper.text()).not.toContain('Acceptance criteria required')
      expect(wrapper.text()).not.toContain('Accountable owner required')
    })
    it('opens the full persisted plan for same-status refinements', async () => {
      const wrapper = await detail({
        ...issue(),
        status: 'PLANNED',
        remediation_approach: 'Agreed approach',
        allowed_actions: ['edit_planning', 'start'],
      })
      await wrapper.get('[aria-labelledby="issue-planning-title"] button').trigger('click')
      await flushPromises()
      expect(wrapper.findComponent(PlanningDialog).exists()).toBe(true)
      expect(wrapper.findComponent(PlanningDialog).props('issue').status).toBe('PLANNED')
      expect(wrapper.findComponent(PlanningDialog).text()).toContain('Save plan')
    })
  })
  it('retains the draft and blocks retries when the reviewed version is stale', async () => {
    vi.mocked(api.completeIssuePlanning).mockRejectedValueOnce(new ApiError('Changed', 409))
    const wrapper = open()
    await wrapper.get('#planning-notes').setValue('Keep my plan')
    await wrapper.get('form').trigger('submit')
    await flushPromises()
    expect(wrapper.get('[role="alert"]').text()).toContain('Discard changes and reload')
    expect(wrapper.get('#planning-notes').element).toHaveProperty('value', 'Keep my plan')
    expect(wrapper.get('[type="submit"]').attributes('disabled')).toBeDefined()
    await wrapper.get('form').trigger('submit')
    expect(api.completeIssuePlanning).toHaveBeenCalledOnce()
    expect(wrapper.emitted('completed')).toBeUndefined()
  })
  it('prefills persisted planning values and retains explicit action identities when reviewing work', async () => {
    const row: ActionRead = {
      id: 91,
      issue_id: 15,
      title: 'Existing task',
      description: null,
      assigned_to_id: null,
      assigned_team_name: 'Recovery Operations',
      application_domain_id: null,
      status: 'TODO',
      target_at: '2026-11-24T12:00:00Z',
      completed_at: null,
      completion_summary: null,
      cancellation_reason: null,
      version: 1,
    }
    const wrapper = open(
      {
        ...issue(),
        remediation_approach: 'Persisted plan',
        responsible_team_name: 'Recovery Operations',
        has_dependencies: true,
        dependency_description: 'Existing dependency',
        planning_notes: 'Existing notes',
      },
      [row, { ...row, id: 92, title: 'Remove this task' }],
    )
    expect(wrapper.get('#planning-approach').element).toHaveProperty('value', 'Persisted plan')
    expect(wrapper.get('#planning-team').text()).toContain('Recovery Operations')
    expect(wrapper.get('#planning-blockers').element).toHaveProperty('value', 'Existing dependency')
    expect(wrapper.get('#planning-action-1').attributes('maxlength')).toBe('255')
    await wrapper.get('#planning-action-1').setValue('Reviewed existing task')
    await wrapper.get('[aria-label="Remove remediation action 2"]').trigger('click')
    await wrapper.get('.planning-add').trigger('click')
    await wrapper.get('#planning-action-3').setValue('New task')
    await wrapper.get('form').trigger('submit')
    await flushPromises()
    expect(api.completeIssuePlanning).toHaveBeenCalledWith(
      15,
      expect.objectContaining({
        removed_action_ids: [92],
        actions: [
          expect.objectContaining({
            id: 91,
            title: 'Reviewed existing task',
            assigned_team_name: 'Recovery Operations',
          }),
          expect.objectContaining({ id: null, title: 'New task' }),
        ],
      }),
    )
  })
  it('reports server errors and allows a retry without losing the draft', async () => {
    vi.mocked(api.completeIssuePlanning).mockRejectedValueOnce(
      new ApiError('Choose an enabled owner', 422),
    )
    const wrapper = open()
    await wrapper.get('form').trigger('submit')
    await flushPromises()
    expect(wrapper.get('[role="alert"]').text()).toContain('Choose an enabled owner')
    expect(wrapper.get('[type="submit"]').attributes('disabled')).toBeUndefined()
    await wrapper.get('form').trigger('submit')
    await flushPromises()
    expect(wrapper.emitted('completed')).toHaveLength(1)
  })
  it('prevents duplicate completion and dismissal while the save is pending', async () => {
    let finish!: (value: IssueDetail) => void
    vi.mocked(api.completeIssuePlanning).mockReturnValueOnce(
      new Promise((resolve) => {
        finish = resolve
      }),
    )
    const wrapper = open()
    await wrapper.get('form').trigger('submit')
    expect(wrapper.get('[type="submit"]').text()).toBe('Saving…')
    await wrapper.get('form').trigger('submit')
    await wrapper.get('dialog').trigger('keydown', { key: 'Escape' })
    expect(wrapper.emitted('close')).toBeUndefined()
    expect(api.completeIssuePlanning).toHaveBeenCalledOnce()
    finish({ ...issue(), status: 'PLANNED' })
    await flushPromises()
    expect(wrapper.emitted('completed')).toHaveLength(1)
  })
  it('can remove every sample action and handles absent optional issue context', async () => {
    const wrapper = open({
      ...issue(),
      owner: null,
      suggested_assignee_id: null,
      reporter: null,
      primary_subject: null,
      target_at: null,
    })
    await wrapper.get('[aria-label="Remove remediation action 1"]').trigger('click')
    await wrapper.get('[aria-label="Remove remediation action 1"]').trigger('click')
    expect(wrapper.findAll('.planning-action-row')).toHaveLength(0)
    expect(wrapper.text()).toContain('No actions added')
    expect(wrapper.get('#planning-owner').text()).toContain('Select an option')
    expect(wrapper.get('.planning-summary').text()).toContain('Not available')
    expectNoWrites()
  })
})

describe('planning detail entry point', () => {
  it('opens PlanningDialog instead of the Plan command and discards local state on reopen', async () => {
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
    const start = () =>
      wrapper.findAll('button').find((button) => button.text() === 'Start planning')!
    await start().trigger('click')
    expect(wrapper.findComponent(PlanningDialog).exists()).toBe(true)
    await wrapper.get('#planning-notes').setValue('A temporary plan')
    await wrapper
      .findAll('button')
      .find((button) => button.text() === 'Discard changes')!
      .trigger('click')
    expect(wrapper.findComponent(PlanningDialog).exists()).toBe(false)
    await start().trigger('click')
    expect(wrapper.get('#planning-notes').element).toHaveProperty('value', '')
    expectNoWrites()
  })
  it('refreshes the saved issue, actions and next-step button after completion', async () => {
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
      .find((button) => button.text() === 'Start planning')!
      .trigger('click')
    await wrapper.get('form#planning-form').trigger('submit')
    await flushPromises()
    expect(wrapper.findComponent(PlanningDialog).exists()).toBe(false)
    expect(wrapper.text()).toContain('Planning completed. A new version has been saved.')
    expect(wrapper.text()).toContain('Start in progress')
    expect(api.getIssueActions).toHaveBeenCalledTimes(2)
  })
  it('cancels without saving, then starts the reviewed plan and offers Verification', async () => {
    const planned: IssueDetail = {
      ...issue(),
      status: 'PLANNED',
      owner: { id: 8, name: 'Emma Laurent' },
      allowed_actions: ['start'],
    }
    const work: ActionRead[] = [1, 2].map((id) => ({
      id,
      issue_id: 15,
      title: `Remediation action ${id}`,
      description: null,
      assigned_to_id: 8,
      application_domain_id: null,
      status: 'TODO',
      target_at: planned.target_at,
      completed_at: null,
      completion_summary: null,
      cancellation_reason: null,
      version: 1,
    }))
    vi.mocked(api.getIssue).mockResolvedValue(planned)
    vi.mocked(api.getIssueActions).mockResolvedValueOnce(work)
    vi.mocked(api.startIssueRemediation).mockResolvedValue({
      ...planned,
      status: 'IN_PROGRESS',
      version: 6,
      allowed_actions: ['submit_for_verification'],
    })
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
    const start = () =>
      wrapper.findAll('button').find((button) => button.text() === 'Start in progress')!
    await start().trigger('click')
    const dialog = wrapper.findComponent(InProgressDialog)
    expect(dialog.text()).toContain('Emma Laurent')
    expect(dialog.text()).toContain(
      new Intl.DateTimeFormat(undefined, { dateStyle: 'medium' }).format(
        new Date(planned.target_at!),
      ),
    )
    expect(dialog.text()).toContain('High')
    expect(dialog.text()).toContain('2 actions')
    await dialog.get('[autofocus]').trigger('click')
    expect(wrapper.findComponent(InProgressDialog).exists()).toBe(false)
    expectNoWrites()
    await start().trigger('click')
    await wrapper.findComponent(InProgressDialog).get('.in-progress-primary').trigger('click')
    await flushPromises()
    expect(wrapper.findComponent(InProgressDialog).exists()).toBe(false)
    expect(api.getIssue).toHaveBeenCalledTimes(1)
    expect(api.getIssueActions).toHaveBeenCalledTimes(2)
    expect(api.startIssueRemediation).toHaveBeenCalledExactlyOnceWith(15, {
      expected_version: planned.version,
      reason: 'Remediation started from the agreed plan.',
    })
    expect(wrapper.findAll('button').some((button) => button.text() === 'Verification')).toBe(true)
    expect(wrapper.text()).toContain('Remediation started. A new version has been saved.')
    expect(wrapper.emitted('navigate')).toBeUndefined()
    expect(work.every((row) => row.status === 'TODO')).toBe(true)
    expect(api.patchIssueAction).not.toHaveBeenCalled()
  })
  it('opens verification without writes, discards drafts and resets when navigating', async () => {
    vi.mocked(api.getIssue).mockResolvedValue({
      ...issue(),
      status: 'VERIFICATION',
      allowed_actions: ['verify_and_close'],
    })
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
    const start = () =>
      wrapper.findAll('button').find((button) => button.text() === 'Verification')!
    await start().trigger('click')
    expect(wrapper.findComponent(VerificationDialog).exists()).toBe(true)
    await wrapper.get('#verification-notes').setValue('Local draft only')
    await wrapper
      .findAll('button')
      .find((button) => button.text() === 'Cancel')!
      .trigger('click')
    await start().trigger('click')
    expect(wrapper.get('#verification-notes').element).toHaveProperty('value', '')
    expect(api.getIssue).toHaveBeenCalledTimes(1)
    expectNoWrites()
    await wrapper.setProps({ issueId: 16 })
    await flushPromises()
    expect(wrapper.findComponent(VerificationDialog).exists()).toBe(false)
  })
  it.each(['CLOSED', 'IN_PROGRESS'])(
    'refreshes the saved verification result as %s',
    async (status) => {
      const current = { ...issue(), status: 'VERIFICATION', allowed_actions: ['verify_and_close'] }
      vi.mocked(api.getIssue).mockResolvedValue(current)
      vi.mocked(api.completeIssueVerification).mockResolvedValue({
        ...current,
        status,
        version: 6,
        allowed_actions: status === 'CLOSED' ? ['reopen'] : ['submit_for_verification'],
        resolution_summary: status === 'CLOSED' ? 'Corrected identifier mappings.' : null,
        resolved_at: status === 'CLOSED' ? '2026-10-31T20:00:00Z' : null,
        resolved_by: status === 'CLOSED' ? { id: 8, name: 'Emma Laurent' } : null,
      })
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
        .find((button) => button.text() === 'Verification')!
        .trigger('click')
      if (status === 'IN_PROGRESS')
        await chooseSelectOption(wrapper, 'verification-result', 'Failed')
      else await wrapper.get('#resolution-summary').setValue('Corrected identifier mappings.')
      await wrapper.get('#verification-notes').setValue('Reviewed the affected records.')
      await wrapper.get('#verification-form').trigger('submit')
      await flushPromises()
      expect(wrapper.findComponent(VerificationDialog).exists()).toBe(false)
      expect(api.getIssueActions).toHaveBeenCalledTimes(2)
      if (status === 'CLOSED') {
        expect(
          wrapper
            .findAll('button')
            .find((button) => button.text() === 'Closed')!
            .attributes('disabled'),
        ).toBeDefined()
        expect(wrapper.text()).toContain('The issue is closed')
        expect(wrapper.text()).toContain('Reopen issue')
        const resolution = wrapper.get('[aria-labelledby="issue-resolution-title"]')
        expect(resolution.text()).toContain('Corrected identifier mappings.')
        expect(resolution.text()).toContain('Emma Laurent')
        expect(resolution.text()).toContain('Resolved at')
      } else expect(wrapper.text()).toContain('returned to remediation')
    },
  )
  it('renders a legacy Closed resolution without invented actor or time', async () => {
    vi.mocked(api.getIssue).mockResolvedValue({ ...issue(), status: 'CLOSED', allowed_actions: [] })
    const wrapper = mount(DataIssueDetail, {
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
    const resolution = wrapper.get('[aria-labelledby="issue-resolution-title"]')
    expect(resolution.text().match(/Not recorded/g)).toHaveLength(3)
    expect(resolution.findAll('input, textarea, select')).toHaveLength(0)
  })
})
