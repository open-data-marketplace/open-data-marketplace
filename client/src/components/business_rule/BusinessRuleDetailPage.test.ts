import { flushPromises, mount } from '@vue/test-utils'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import * as api from '../../services/businessRules'
import * as quality from '../../services/dataQuality'
import { listLogicalAttributes } from '../../services/logicalDataModels'
import { ApiError } from '../../services/auth'
import BusinessRuleDetailPage from './BusinessRuleDetailPage.vue'

vi.mock('../../services/businessRules', () => ({
  getBusinessRule: vi.fn(),
  getBusinessRuleVersions: vi.fn(),
  listRuleManagementDomains: vi.fn(),
}))
vi.mock('../../services/dataQuality', () => ({ getQualityCheck: vi.fn() }))
vi.mock('../../services/logicalDataModels', () => ({ listLogicalAttributes: vi.fn() }))
const rule: api.BusinessRuleDetail = {
  id: 7,
  rule_key: 'CUSTOMER_IDENTIFIER_REQUIRED',
  version: 3,
  previous_version_id: 6,
  name: 'Customer profiles must have an identifier',
  code: 'BR-CUS-001',
  description:
    'Every customer profile must contain a customer identifier before it can be used for servicing.',
  rule_type: 'VALIDATION',
  expression: 'customer_profile_id IS NOT NULL',
  expression_language: 'SQL',
  status: 'published',
  severity: 'high',
  change_reason: 'Clarified the customer identifier requirement.',
  data_domain: { id: 1, name: 'Customer' },
  owner: { id: 10, display_name: 'Emma van Dijk' },
  steward: { id: 11, display_name: 'Thomas de Boer' },
  created_by: { id: 10, display_name: 'Emma van Dijk' },
  logical_entities: [
    {
      id: 20,
      name: 'Customer profile',
      code: 'CUSTOMER_PROFILE',
      logical_data_model_id: 3,
      logical_data_model_name: 'Customer foundations',
    },
  ],
  logical_attributes: [
    {
      id: 30,
      name: 'Customer identifier',
      code: 'CUSTOMER_ID',
      logical_entity_id: 20,
      logical_entity_name: 'Customer profile',
      logical_data_model_name: 'Customer foundations',
    },
  ],
  data_quality_checks: [
    {
      id: 40,
      name: 'Customer identifier must be present',
      check_type: 'completeness',
      severity: 'high',
      status: 'active',
      asset_id: 5,
      asset_name: 'customer_profile',
      source_system_name: 'Customer Data Platform',
    },
  ],
  is_latest_version: true,
  latest_version_id: 7,
  latest_version: 3,
  created_at: '2026-11-07T09:30:00Z',
  updated_at: '2026-11-07T09:30:00Z',
}
const history: api.BusinessRuleVersionPage = {
  items: [
    {
      id: 7,
      version: 3,
      previous_version_id: 6,
      name: rule.name,
      status: 'published',
      severity: 'high',
      data_domain_id: 1,
      data_domain_name: 'Customer',
      change_reason: rule.change_reason,
      created_by: rule.created_by,
      created_at: rule.created_at,
      updated_at: rule.updated_at,
    },
  ],
  offset: 0,
  limit: 25,
  total: 1,
}
const wrappers: ReturnType<typeof mount>[] = []
function open() {
  // The evidence dialog is already tested independently; this page owns loading and selecting its Check.
  const wrapper = mount(BusinessRuleDetailPage, {
    props: { ruleId: 7 },
    global: {
      stubs: {
        AssetQualityCheckDialog: {
          props: ['check'],
          template: '<div role="dialog">{{ check.name }}</div>',
        },
      },
    },
  })
  wrappers.push(wrapper)
  return wrapper
}
beforeEach(() => {
  // Start each reader with explicit Domain management and one complete immutable snapshot.
  vi.resetAllMocks()
  vi.mocked(api.getBusinessRule).mockResolvedValue(rule)
  vi.mocked(api.getBusinessRuleVersions).mockResolvedValue(history)
  vi.mocked(api.listRuleManagementDomains).mockResolvedValue([rule.data_domain])
})
afterEach(() => {
  wrappers.splice(0).forEach((wrapper) => wrapper.unmount())
})

describe('Business Rule detail', () => {
  it('shows requirement, direct relationships, governance and the permitted edit destination', async () => {
    // All three mapping kinds retain their own context and are not inferred from one another.
    const wrapper = open()
    await flushPromises()
    expect(wrapper.get('h1').text()).toBe(rule.name)
    expect(wrapper.get('.rule-detail__expression').text()).toBe(rule.expression)
    expect(wrapper.get('[data-rule-section=entities]').text()).toContain('Customer foundations')
    expect(wrapper.get('[data-rule-section=attributes]').text()).toContain('CUSTOMER_ID')
    expect(wrapper.get('[data-rule-section=checks]').text()).toContain('customer_profile')
    expect(wrapper.get('.rule-detail__sidebar').text()).toContain('Emma van Dijk')
    expect(wrapper.get('a[href="#business-rules/7/edit"]').text()).toBe('Edit rule')
  })
  it('shows historical content without an edit action and links to the latest version', async () => {
    // Reading an old snapshot cannot accidentally turn into editing the current Rule.
    vi.mocked(api.getBusinessRule).mockResolvedValue({
      ...rule,
      id: 6,
      version: 2,
      is_latest_version: false,
      logical_entities: [],
    })
    const wrapper = open()
    await flushPromises()
    expect(wrapper.get('[role=status]').text()).toContain('viewing version 2')
    expect(wrapper.find('a[href$="/edit"]').exists()).toBe(false)
    expect(wrapper.get('[data-rule-section=entities]').text()).toContain(
      'No logical entities linked.',
    )
    expect(wrapper.get('[data-rule-section=attributes]').text()).toContain('Customer identifier')
  })
  it('keeps Rule reads available if management or history reads fail', async () => {
    // Independent support panels must not replace readable business content with an error page.
    vi.mocked(api.listRuleManagementDomains).mockRejectedValue(new Error('Denied'))
    vi.mocked(api.getBusinessRuleVersions).mockRejectedValueOnce(new Error('Offline'))
    const wrapper = open()
    await flushPromises()
    expect(wrapper.get('h1').text()).toBe(rule.name)
    expect(wrapper.find('a[href$="/edit"]').exists()).toBe(false)
    expect(wrapper.text()).toContain('Version history could not be loaded.')
    vi.mocked(api.getBusinessRuleVersions).mockResolvedValue(history)
    await wrapper
      .findAll('button')
      .find((button) => button.text() === 'Retry version history')!
      .trigger('click')
    await flushPromises()
    expect(wrapper.text()).not.toContain('Version history could not be loaded.')
  })
  it('loads full Check evidence lazily and lets a failed open be retried', async () => {
    // A relationship summary never pretends to contain execution history or current outcomes.
    vi.mocked(quality.getQualityCheck).mockRejectedValueOnce(new Error('Offline'))
    const wrapper = open()
    await flushPromises()
    const button = wrapper.get(
      'button[aria-label="View check Customer identifier must be present"]',
    )
    await button.trigger('click')
    await flushPromises()
    expect(wrapper.text()).toContain('This check could not be opened.')
    vi.mocked(quality.getQualityCheck).mockResolvedValue({
      id: 40,
      name: 'Full Check evidence',
    } as quality.DataQualityCheckRead)
    await button.trigger('click')
    await flushPromises()
    expect(wrapper.get('[role=dialog]').text()).toBe('Full Check evidence')
    expect(quality.getQualityCheck).toHaveBeenCalledWith(40)
  })
  it('reports missing Rules with a retry instead of showing stale content', async () => {
    // Error states have an actionable retry while avoiding disclosure of unavailable metadata.
    vi.mocked(api.getBusinessRule).mockRejectedValueOnce(new ApiError('Missing', 404))
    const wrapper = open()
    await flushPromises()
    expect(wrapper.get('[role=alert]').text()).toContain('Business Rule not found.')
    await wrapper.get('[role=alert] button').trigger('click')
    await flushPromises()
    expect(wrapper.get('h1').text()).toBe(rule.name)
  })
  it('ignores an older in-flight snapshot after the route selects another version', async () => {
    // Version navigation must never be undone by an earlier slow response.
    let finish!: (result: api.BusinessRuleDetail) => void
    vi.mocked(api.getBusinessRule).mockReturnValueOnce(
      new Promise((resolve) => {
        finish = resolve
      }),
    )
    const wrapper = open()
    await wrapper.setProps({ ruleId: 8 })
    await flushPromises()
    finish({ ...rule, name: 'Old stale content' })
    await flushPromises()
    expect(wrapper.get('h1').text()).toBe(rule.name)
    expect(wrapper.text()).not.toContain('Old stale content')
  })
  it('resolves Attribute navigation without requiring an explicit parent Entity mapping', async () => {
    // The independent Attribute mapping stays navigable even when the Rule has no linked Entities.
    vi.mocked(api.getBusinessRule).mockResolvedValue({ ...rule, logical_entities: [] })
    vi.mocked(listLogicalAttributes).mockRejectedValueOnce(new Error('Unavailable'))
    const wrapper = open()
    await flushPromises()
    await wrapper
      .findAll('button')
      .find((button) => button.text() === 'Customer identifier')!
      .trigger('click')
    await flushPromises()
    expect(listLogicalAttributes).toHaveBeenCalledWith(20, { limit: 1 })
    expect(wrapper.text()).toContain('This attribute is unavailable')
  })
})
