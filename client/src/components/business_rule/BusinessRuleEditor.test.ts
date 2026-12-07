import { mount, flushPromises } from '@vue/test-utils'
import { afterEach, beforeEach, expect, it, vi } from 'vitest'
import BusinessRuleEditor from './BusinessRuleEditor.vue'
import RuleLinkSelector from './RuleLinkSelector.vue'
import { ApiError } from '../../services/auth'
import { resolveUnsavedDecision, unsavedDecision } from '../../composables/useUnsavedChanges'
import {
  createBusinessRule,
  createBusinessRuleVersion,
  getBusinessRule,
  listRuleManagementDomains,
  type BusinessRuleDetail,
} from '../../services/businessRules'
vi.mock('../../services/businessRules', () => ({
  createBusinessRule: vi.fn(),
  createBusinessRuleVersion: vi.fn(),
  getBusinessRule: vi.fn(),
  listRuleManagementDomains: vi.fn(),
}))
const row: BusinessRuleDetail = {
  id: 10,
  rule_key: 'POLICY',
  name: 'Policy dates',
  code: 'BR-POL',
  version: 3,
  previous_version_id: 9,
  rule_type: 'VALIDATION',
  description: 'Date rules',
  expression: 'end > start',
  expression_language: 'pseudo_code',
  status: 'published',
  severity: 'medium',
  change_reason: 'Earlier revision',
  data_domain: { id: 2, name: 'Insurance' },
  owner: null,
  steward: null,
  created_by: { id: 1, display_name: 'Author' },
  logical_entities: [
    {
      id: 1,
      name: 'Policy',
      code: 'POL',
      logical_data_model_id: 1,
      logical_data_model_name: 'Policy model',
    },
  ],
  logical_attributes: [
    {
      id: 2,
      name: 'start',
      code: 'START',
      logical_entity_id: 1,
      logical_entity_name: 'Policy',
      logical_data_model_name: 'Policy model',
    },
  ],
  data_quality_checks: [
    {
      id: 3,
      name: 'Date check',
      asset_id: 8,
      asset_name: 'policy_table',
      source_system_name: 'Insurance',
      check_type: 'VALIDATION',
      severity: 'medium',
      status: 'active',
    },
  ],
  is_latest_version: true,
  latest_version_id: 10,
  latest_version: 3,
  created_at: '2026-01-01T00:00:00Z',
  updated_at: '2026-01-01T00:00:00Z',
}
let wrapper: ReturnType<typeof mount> | undefined
beforeEach(() => {
  vi.clearAllMocks()
  window.history.replaceState(null, '', '/#business-rules/create')
  vi.mocked(listRuleManagementDomains).mockResolvedValue([{ id: 2, name: 'Insurance' }])
  vi.mocked(getBusinessRule).mockResolvedValue(structuredClone(row))
  vi.mocked(createBusinessRule).mockResolvedValue({ ...row, id: 11, version: 1 })
  vi.mocked(createBusinessRuleVersion).mockResolvedValue({ ...row, id: 12, version: 4 })
})
afterEach(() => {
  wrapper?.unmount()
  wrapper = undefined
  resolveUnsavedDecision(false)
})
async function open(props: { ruleId?: number; initialDomainId?: number } = {}) {
  wrapper = mount(BusinessRuleEditor, {
    props,
    global: { stubs: { UserSelect: true, RuleLinkSelector: true } },
  })
  await flushPromises()
  return wrapper
}
it('preselects a sole authorized domain and uses supported create defaults', async () => {
  const w = await open()
  expect((w.get('[name=data_domain_id]').element as HTMLSelectElement).value).toBe('2')
  expect((w.get('[name=status]').element as HTMLSelectElement).value).toBe('draft')
  expect((w.get('[name=rule_type]').element as HTMLSelectElement).value).toBe('')
  expect(w.text()).toContain('Creating this rule saves version 1.')
  expect(w.find('[name=rule_key]').attributes('readonly')).toBeUndefined()
})
it('uses a full-width overview hero and integrated breadcrumbs only when creating a rule', async () => {
  // Authoring starts in the catalogue banner while existing version editing keeps its current header.
  const w = await open()
  const banner = w.get('.rule-editor-banner')
  expect(banner.classes()).toContain('entity-hero--bleed')
  expect(banner.attributes('data-hero-family')).toBe('business-rule')
  expect(banner.get('.app-breadcrumb').attributes('data-breadcrumb-placement')).toBe('integrated')
  expect(banner.get('h1').text()).toBe('Create business rule')
  expect(w.find('.rule-editor .entity-hero').exists()).toBe(false)
  expect(w.findAll('h1')).toHaveLength(1)
  w.unmount()
  const editor = await open({ ruleId: 10 })
  expect(editor.get('.entity-hero--bleed').attributes('data-entity-emphasis')).toBe('detail')
  expect(editor.get('.entity-hero--bleed h1').text()).toBe('Edit business rule')
})
it('accepts permitted filter preselection but never replaces an unauthorized filter', async () => {
  const w = await open({ initialDomainId: 99 })
  expect((w.get('[name=data_domain_id]').element as HTMLSelectElement).value).toBe('0')
  expect(w.get('[type=submit]').attributes('disabled')).toBeDefined()
  w.unmount()
  const allowed = await open({ initialDomainId: 2 })
  expect((allowed.get('[name=data_domain_id]').element as HTMLSelectElement).value).toBe('2')
})
it('keeps multiple permitted domains unselected and explains no assignments', async () => {
  vi.mocked(listRuleManagementDomains).mockResolvedValue([
    { id: 2, name: 'Insurance' },
    { id: 3, name: 'Finance' },
  ])
  const w = await open()
  expect((w.get('[name=data_domain_id]').element as HTMLSelectElement).value).toBe('0')
  w.unmount()
  vi.mocked(listRuleManagementDomains).mockResolvedValue([])
  const denied = await open()
  expect(denied.text()).toContain('No eligible Data Domain allows Business Rule contributions')
  expect(denied.find('form').exists()).toBe(false)
})
it('submits complete independent relationship sets and navigates with returned identity', async () => {
  const w = await open()
  await w.get('[name=rule_type]').setValue('VALIDATION')
  await w.get('[name=name]').setValue('New requirement')
  await w.get('[name=code]').setValue('NEW')
  await w.get('[name=rule_key]').setValue('NEW-RULE')
  await w.get('form').trigger('submit')
  await flushPromises()
  expect(createBusinessRule).toHaveBeenCalledWith(
    expect.objectContaining({
      rule_key: 'NEW-RULE',
      data_domain_id: 2,
      logical_entity_ids: [],
      logical_attribute_ids: [],
      data_quality_check_ids: [],
      status: 'draft',
    }),
  )
  expect(window.location.hash).toBe('#business-rules?saved=11&version=1')
})
it('loads a snapshot, keeps rule key immutable, disables no-op saves and clears only selected sets', async () => {
  const w = await open({ ruleId: 10 })
  expect(w.text()).toContain('Saving creates version 4. Version 3 and its links remain unchanged.')
  expect(w.get('[name=rule_key]').attributes('readonly')).toBeDefined()
  expect(w.get('[type=submit]').attributes('disabled')).toBeDefined()
  await w.get('[aria-label="Remove Policy"]').trigger('click')
  await w.get('[aria-label="Remove Date check"]').trigger('click')
  await w.get('form').trigger('submit')
  await flushPromises()
  expect(createBusinessRuleVersion).toHaveBeenCalledWith(
    10,
    expect.objectContaining({
      logical_entity_ids: [],
      logical_attribute_ids: [2],
      data_quality_check_ids: [],
    }),
  )
  expect(vi.mocked(createBusinessRuleVersion).mock.calls[0][1]).not.toHaveProperty('rule_key')
  expect(window.location.hash).toBe('#business-rules?saved=12&version=4')
})
it('denies editing when only the destination is manageable', async () => {
  vi.mocked(listRuleManagementDomains).mockResolvedValue([{ id: 3, name: 'Finance' }])
  const w = await open({ ruleId: 10 })
  expect(w.text()).toContain('management permission for this rule’s current Data Domain')
  expect(w.find('form').exists()).toBe(false)
  expect(createBusinessRuleVersion).not.toHaveBeenCalled()
})
it('keeps historical versions read-only and offers a deliberate latest-version link', async () => {
  vi.mocked(getBusinessRule).mockResolvedValue({
    ...row,
    is_latest_version: false,
    latest_version_id: 12,
    latest_version: 4,
  })
  const w = await open({ ruleId: 10 })
  expect(w.text()).toContain('Historical versions are read-only')
  expect(w.get('[type=submit]').attributes('disabled')).toBeDefined()
})
it.each([403, 409, 422, 503])(
  'preserves entered values after a %s save failure',
  async (status) => {
    vi.mocked(createBusinessRuleVersion).mockRejectedValue(
      new ApiError(
        status === 422 ? 'No material Business Rule change was supplied' : 'Save rejected',
        status,
      ),
    )
    const w = await open({ ruleId: 10 })
    await w.get('[name=name]').setValue('My retained draft')
    await w.get('form').trigger('submit')
    await flushPromises()
    expect((w.get('[name=name]').element as HTMLInputElement).value).toBe('My retained draft')
    expect(window.location.hash).toBe('#business-rules/create')
    expect(createBusinessRuleVersion).toHaveBeenCalledTimes(1)
    if (status === 409) expect(w.text()).toContain('Open latest version')
  },
)
it('keeps existing form links when a selector is cancelled', async () => {
  const w = await open({ ruleId: 10 })
  const button = w.findAll('button').find((item) => item.text().includes('Add entities'))!
  await button.trigger('click')
  w.getComponent(RuleLinkSelector).vm.$emit('close')
  await flushPromises()
  expect(w.find('[aria-label="Remove Policy"]').exists()).toBe(true)
})
it('requires an explicit discard decision for dirty cancellation', async () => {
  const w = await open()
  await w.get('[name=name]').setValue('Unsaved name')
  await w
    .findAll('button')
    .find((item) => item.text() === 'Cancel')!
    .trigger('click')
  expect(unsavedDecision.value).not.toBeNull()
  resolveUnsavedDecision(false)
  await flushPromises()
  expect(window.location.hash).toBe('#business-rules/create')
})

it('shows structured field validation and keeps the invalid value for correction', async () => {
  vi.mocked(createBusinessRule).mockRejectedValue(
    new ApiError('Validation failed', 422, [{ loc: ['body', 'name'], msg: 'Name is required' }]),
  )
  const w = await open()
  await w.get('[name=rule_type]').setValue('VALIDATION')
  await w.get('[name=name]').setValue(' ')
  await w.get('form').trigger('submit')
  await flushPromises()
  expect(w.get('[name=name]').attributes('aria-invalid')).toBe('true')
  expect(w.text()).toContain('Name is required')
})

it('prevents duplicate submissions while a save is in progress', async () => {
  let finish: (row: BusinessRuleDetail) => void = () => {}
  vi.mocked(createBusinessRule).mockReturnValue(
    new Promise((resolve) => {
      finish = resolve
    }),
  )
  const w = await open()
  await w.get('[name=rule_type]').setValue('VALIDATION')
  await w.get('[name=name]').setValue('Pending')
  await w.get('form').trigger('submit')
  await w.get('form').trigger('submit')
  expect(createBusinessRule).toHaveBeenCalledTimes(1)
  finish({ ...row, id: 14, version: 1 })
  await flushPromises()
})

it('opens the latest version after one explicit discard decision following a conflict', async () => {
  vi.mocked(createBusinessRuleVersion).mockRejectedValue(
    new ApiError('Business Rule version is stale', 409),
  )
  const w = await open({ ruleId: 10 })
  await w.get('[name=name]').setValue('My stale draft')
  await w.get('form').trigger('submit')
  await flushPromises()
  vi.mocked(getBusinessRule).mockResolvedValue({
    ...row,
    latest_version_id: 12,
    latest_version: 4,
    is_latest_version: false,
  })
  await w
    .findAll('button')
    .find((item) => item.text() === 'Open latest version')!
    .trigger('click')
  await flushPromises()
  expect(unsavedDecision.value).not.toBeNull()
  resolveUnsavedDecision(true)
  await flushPromises()
  expect(window.location.hash).toBe('#business-rules/12/edit')
  expect(unsavedDecision.value).toBeNull()
})
