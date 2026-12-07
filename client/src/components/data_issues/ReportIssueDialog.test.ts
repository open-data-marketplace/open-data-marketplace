import { mount, flushPromises } from '@vue/test-utils'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import ReportIssueDialog from './ReportIssueDialog.vue'
import * as api from '../../services/dataIssues'
import { agentAvailabilityKey } from '../../composables/useAgentAvailability'
import { ref } from 'vue'
import { chooseSelectOption } from '../../testUtils'
import * as domains from '../../services/domains'
import * as sources from '../../services/sourceSystems'
vi.mock('../../services/domains', async (original) => ({
  ...(await original<typeof import('../../services/domains')>()),
  listDomains: vi.fn(),
}))
vi.mock('../../services/sourceSystems', async (original) => ({
  ...(await original<typeof import('../../services/sourceSystems')>()),
  getSourceSystem: vi.fn(),
}))
vi.mock('../../services/dataIssues', async (original) => ({
  ...(await original<typeof import('../../services/dataIssues')>()),
  reportIssue: vi.fn(),
  searchIssueCandidates: vi.fn(async () => []),
  getIssueAssignmentCandidates: vi.fn(async () => []),
  validateIssueContext: vi.fn(),
}))
const wrappers: ReturnType<typeof mount>[] = []
function dialog() {
  // Real shared controls exercise the intake contract without a backend transport.
  const wrapper = mount(ReportIssueDialog, {
    global: { provide: { [agentAvailabilityKey as symbol]: ref(true) } },
    attachTo: document.body,
    props: {
      subject: { subject_type: 'data_product', subject_id: 30, role: 'PRIMARY' },
      subjectName: 'Customer Insights',
      domainId: 10,
      domainName: 'Customer',
      candidateProductId: 30,
    },
  })
  wrappers.push(wrapper)
  return wrapper
}
async function fill(wrapper: ReturnType<typeof dialog>) {
  // Reporter prose is preserved as a draft until the server confirms creation.
  await wrapper.get('input[name="title"]').setValue('Missing renewal data')
  await wrapper.get('textarea[name="description"]').setValue('Renewal records are missing')
}
beforeEach(() => vi.clearAllMocks())
afterEach(() => {
  wrappers.forEach((wrapper) => wrapper.unmount())
  wrappers.length = 0
})
describe('product issue intake', () => {
  it('sends a selected Data Quality issue type with the subject context', async () => {
    vi.mocked(api.validateIssueContext).mockResolvedValue({
      title: 'Completeness check failed',
      description: 'Renewal IDs are missing.',
      category: 'QUALITY',
    })
    const wrapper = dialog()
    const categoryId = wrapper.get('.issue-form [role="combobox"]').attributes('id')
    if (!categoryId) throw new Error('Issue type picker has no ID')
    await chooseSelectOption(wrapper, categoryId, 'Data quality')
    await wrapper.get('.use-case-context-trigger').trigger('click')
    expect(wrapper.text()).toContain('quality concern and expected outcome')
    const editor = wrapper.get('[role="textbox"]')
    editor.element.textContent = 'The renewal completeness check failed'
    await editor.trigger('input')
    await wrapper.get('.context-dialog__footer .button-primary').trigger('click')
    await flushPromises()
    expect(api.validateIssueContext).toHaveBeenCalledWith(
      expect.objectContaining({
        category: 'QUALITY',
        subject: { subject_type: 'data_product', subject_id: 30, role: 'PRIMARY' },
      }),
      expect.any(AbortSignal),
    )
  })
  it('validates notes and fills issue details without changing assignment or evidence', async () => {
    vi.mocked(api.validateIssueContext).mockResolvedValue({
      title: 'Missing renewal data',
      description: 'Renewal records are absent.',
      expected_state: 'Renewal records are available.',
      business_impact: 'Retention review is delayed.',
      category: 'COVERAGE',
      suggested_assignee_id: 12,
      suggested_assignee_name: 'Alex Example',
      evidence_url: 'https://example.test/generated-evidence',
    })
    const wrapper = dialog()
    await wrapper.get('input[name="evidence_url"]').setValue('https://example.test/evidence')
    await wrapper.get('.use-case-context-trigger').trigger('click')
    const editor = wrapper.get('[role="textbox"]')
    editor.element.textContent = 'Renewal meeting notes'
    await editor.trigger('input')
    await wrapper.get('.context-dialog__footer .button-primary').trigger('click')
    await flushPromises()
    expect(api.validateIssueContext).toHaveBeenCalledWith(
      {
        context: 'Renewal meeting notes',
        subject: { subject_type: 'data_product', subject_id: 30, role: 'PRIMARY' },
        data_domain_id: 10,
        category: null,
      },
      expect.any(AbortSignal),
    )
    expect((wrapper.get('input[name="title"]').element as HTMLInputElement).value).toBe('')
    await wrapper.get('.context-dialog__footer .button-secondary').trigger('click')
    expect((wrapper.get('input[name="title"]').element as HTMLInputElement).value).toBe(
      'Missing renewal data',
    )
    expect((wrapper.get('textarea[name="description"]').element as HTMLTextAreaElement).value).toBe(
      'Renewal records are absent.',
    )
    expect((wrapper.get('input[name="evidence_url"]').element as HTMLInputElement).value).toBe(
      'https://example.test/generated-evidence',
    )
    expect(wrapper.get('[data-testid="issue-assignee-picker"]').text()).toContain('Alex Example')
    expect(wrapper.text()).toContain('Missing data or coverage')
    expect(api.reportIssue).not.toHaveBeenCalled()
  })
  it('validates required text and title length without submitting', async () => {
    const wrapper = dialog()
    await wrapper.get('form').trigger('submit')
    expect(wrapper.findAll('[aria-invalid="true"]')).toHaveLength(2)
    await wrapper.get('input[name="title"]').setValue('x'.repeat(256))
    await wrapper.get('form').trigger('submit')
    expect(wrapper.text()).toContain('Use 255 characters or fewer.')
    expect(api.reportIssue).not.toHaveBeenCalled()
  })
  it('creates unclassified, unassigned intake with one primary Product', async () => {
    const wrapper = dialog()
    await fill(wrapper)
    vi.mocked(api.reportIssue).mockResolvedValue({
      reference: 'DI-CONFIRMED',
      data_domain: { id: 10, name: 'Customer' },
    } as api.IssueDetail)
    await wrapper.get('form').trigger('submit')
    await flushPromises()
    expect(api.reportIssue).toHaveBeenCalledWith(
      expect.objectContaining({
        category: null,
        suggested_assignee_id: null,
        data_domain_id: 10,
        subjects: [{ subject_type: 'data_product', subject_id: 30, role: 'PRIMARY' }],
      }),
    )
    expect(wrapper.emitted('reported')?.[0]?.[0]).toMatchObject({ reference: 'DI-CONFIRMED' })
  })
  it('retains input and exposes server field errors for correction', async () => {
    const wrapper = dialog()
    await fill(wrapper)
    vi.mocked(api.reportIssue).mockRejectedValue(
      new api.IssueReportError('Review your title', 422, { title: 'Choose a shorter title' }),
    )
    await wrapper.get('form').trigger('submit')
    await flushPromises()
    expect((wrapper.get('input[name="title"]').element as HTMLInputElement).value).toBe(
      'Missing renewal data',
    )
    expect(wrapper.text()).toContain('Choose a shorter title')
    expect(wrapper.emitted('reported')).toBeUndefined()
  })
  it('coalesces repeated submission and prevents dismissal while pending', async () => {
    const wrapper = dialog()
    await fill(wrapper)
    let resolve!: (value: api.IssueDetail) => void
    vi.mocked(api.reportIssue).mockReturnValue(
      new Promise((done) => {
        resolve = done
      }),
    )
    await wrapper.get('form').trigger('submit')
    await wrapper.get('form').trigger('submit')
    expect(api.reportIssue).toHaveBeenCalledTimes(1)
    expect(wrapper.get('[data-testid="submit-product-issue"]').attributes('disabled')).toBeDefined()
    expect(wrapper.get('[aria-label="Close Report an issue"]').attributes('disabled')).toBeDefined()
    resolve({ reference: 'DI-CONFIRMED' } as api.IssueDetail)
    await flushPromises()
  })
})

it.each([
  ['asset', 40],
  ['business_term', 41],
  ['glossary', 42],
  ['use_case', 43],
] as const)('offers subject-specific generation for %s issues', async (kind, identity) => {
  // The same intake form sends the selected catalogue identity for every supported subject.
  vi.mocked(api.validateIssueContext).mockResolvedValue({
    title: 'Concern',
    description: 'Details',
  })
  const wrapper = mount(ReportIssueDialog, {
    global: { provide: { [agentAvailabilityKey as symbol]: ref(true) } },
    attachTo: document.body,
    props: {
      subject: { subject_type: kind, subject_id: identity, role: 'PRIMARY' },
      subjectName: 'Selected subject',
      domainId: 10,
      domainName: 'Customer',
    },
  })
  wrappers.push(wrapper)
  await wrapper.get('.use-case-context-trigger').trigger('click')
  const editor = wrapper.get('[role="textbox"]')
  editor.element.textContent = 'Concern notes'
  await editor.trigger('input')
  await wrapper.get('.context-dialog__footer .button-primary').trigger('click')
  await flushPromises()
  expect(api.validateIssueContext).toHaveBeenCalledWith(
    expect.objectContaining({
      subject: { subject_type: kind, subject_id: identity, role: 'PRIMARY' },
      data_domain_id: 10,
    }),
    expect.any(AbortSignal),
  )
})

it('offers context generation when reporting a Use Case', async () => {
  // Use Case intake shares the report form while keeping its own subject and Domain route.
  const wrapper = mount(ReportIssueDialog, {
    global: { provide: { [agentAvailabilityKey as symbol]: ref(true) } },
    attachTo: document.body,
    props: {
      subject: { subject_type: 'use_case', subject_id: 42, role: 'PRIMARY' },
      subjectName: 'Application Portfolio Optimisation',
      domainId: 2,
      domainName: 'IT',
    },
  })
  wrappers.push(wrapper)
  expect(wrapper.text()).toContain('Use case')
  expect(wrapper.text()).toContain('Application Portfolio Optimisation')
  expect(wrapper.find('.use-case-context-trigger').exists()).toBe(true)
  await fill(wrapper)
  vi.mocked(api.reportIssue).mockResolvedValue({ reference: 'DI-USE' } as api.IssueDetail)
  await wrapper.get('form').trigger('submit')
  await flushPromises()
  expect(api.reportIssue).toHaveBeenCalledWith(
    expect.objectContaining({
      data_domain_id: 2,
      subjects: [{ subject_type: 'use_case', subject_id: 42, role: 'PRIMARY' }],
    }),
  )
})

it('requires a reporter-selected Domain for an Asset without a routing association', async () => {
  // Asset 1339 has neither a Source System nor a Product, so the reporter names its triage Domain.
  vi.mocked(domains.listDomains).mockResolvedValue([
    {
      id: 2,
      name: 'Customer',
      description: 'Customer data',
      functional_owner_id: 7,
      icon: 'database',
    },
  ])
  const wrapper = mount(ReportIssueDialog, {
    global: { provide: { [agentAvailabilityKey as symbol]: ref(true) } },
    attachTo: document.body,
    props: {
      subject: { subject_type: 'asset', subject_id: 1339, role: 'PRIMARY' },
      subjectName: 'absence_category',
    },
  })
  wrappers.push(wrapper)
  await flushPromises()
  expect(wrapper.text()).toContain('Data asset')
  expect(wrapper.text()).toContain('Responsible Data Domain')
  expect(wrapper.get('.use-case-context-trigger').attributes('disabled')).toBeDefined()
  await fill(wrapper)
  await wrapper.get('form').trigger('submit')
  expect(wrapper.text()).toContain('Choose a responsible Data Domain.')
  expect(api.reportIssue).not.toHaveBeenCalled()
  const domainSelectId = wrapper.get('.issue-domain-choice [role="combobox"]').attributes('id')
  expect(domainSelectId).toBeTruthy()
  await chooseSelectOption(wrapper, domainSelectId!, 'Customer')
  expect(wrapper.get('.use-case-context-trigger').attributes('disabled')).toBeUndefined()
  vi.mocked(api.reportIssue).mockResolvedValue({ reference: 'DI-ASSET' } as api.IssueDetail)
  await wrapper.get('form').trigger('submit')
  await flushPromises()
  expect(api.reportIssue).toHaveBeenCalledWith(
    expect.objectContaining({
      data_domain_id: 2,
      subjects: [{ subject_type: 'asset', subject_id: 1339, role: 'PRIMARY' }],
    }),
  )
})

it('uses an Asset Source System Data Domain and shows its Application Domain', async () => {
  // An assigned Source System fixes triage while its application association remains visible context.
  vi.mocked(sources.getSourceSystem).mockResolvedValue({
    id: 3,
    name: 'Customer warehouse',
    data_domain_id: 2,
    data_domain_name: 'Customer',
    application_domain_id: 8,
    application_domain_name: 'Customer applications',
  } as Awaited<ReturnType<typeof sources.getSourceSystem>>)
  const wrapper = mount(ReportIssueDialog, {
    attachTo: document.body,
    props: {
      subject: { subject_type: 'asset', subject_id: 1339, role: 'PRIMARY' },
      subjectName: 'absence_category',
      sourceSystemId: 3,
      initialCategory: 'QUALITY',
    },
  })
  wrappers.push(wrapper)
  await flushPromises()
  expect(wrapper.text()).toContain('Customer warehouse')
  expect(wrapper.text()).toContain('Customer applications')
  expect(wrapper.text()).toContain('Customer')
  expect(wrapper.find('.issue-domain-choice').exists()).toBe(false)
  await fill(wrapper)
  vi.mocked(api.reportIssue).mockResolvedValue({ reference: 'DI-ASSET' } as api.IssueDetail)
  await wrapper.get('form').trigger('submit')
  await flushPromises()
  expect(api.reportIssue).toHaveBeenCalledWith(
    expect.objectContaining({
      data_domain_id: 2,
      category: 'QUALITY',
      subjects: [{ subject_type: 'asset', subject_id: 1339, role: 'PRIMARY' }],
    }),
  )
})

it('asks for triage when an Asset Source System is enterprise-shared', async () => {
  // No Source System Data Domain is a deliberate shared state, even when Application Domain is absent.
  vi.mocked(sources.getSourceSystem).mockResolvedValue({
    id: 3,
    name: 'Shared warehouse',
    data_domain_id: null,
    application_domain_id: null,
  } as Awaited<ReturnType<typeof sources.getSourceSystem>>)
  vi.mocked(domains.listDomains).mockResolvedValue([
    {
      id: 2,
      name: 'Customer',
      description: 'Customer data',
      functional_owner_id: 7,
      icon: 'database',
    },
  ])
  const wrapper = mount(ReportIssueDialog, {
    attachTo: document.body,
    props: {
      subject: { subject_type: 'asset', subject_id: 1339, role: 'PRIMARY' },
      subjectName: 'absence_category',
      sourceSystemId: 3,
    },
  })
  wrappers.push(wrapper)
  await flushPromises()
  expect(wrapper.text()).toContain('Shared warehouse')
  expect(wrapper.text()).not.toContain('Application domain')
  const choice = wrapper.get('.issue-domain-choice [role="combobox"]')
  await chooseSelectOption(wrapper, choice.attributes('id')!, 'Customer')
  await fill(wrapper)
  vi.mocked(api.reportIssue).mockResolvedValue({ reference: 'DI-SHARED' } as api.IssueDetail)
  await wrapper.get('form').trigger('submit')
  await flushPromises()
  expect(api.reportIssue).toHaveBeenCalledWith(expect.objectContaining({ data_domain_id: 2 }))
})
