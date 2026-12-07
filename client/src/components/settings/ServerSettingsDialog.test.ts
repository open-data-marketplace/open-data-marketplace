import { flushPromises, mount } from '@vue/test-utils'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import ServerSettingsDialog from './ServerSettingsDialog.vue'
import AppSelect from '../shared/AppSelect.vue'
import { listDomains } from '../../services/domains'
vi.mock('../../services/domains', () => ({ listDomains: vi.fn() }))
import {
  listAgentTools,
  listAgentInvocations,
  configureExternalAgent,
  cleanupExternalAgents,
  deleteExternalAgent,
  expireExternalAgent,
  updateExternalAgentExpiry,
  createExternalAgent,
  listExternalAgents,
  revokeExternalAgent,
} from '../../services/externalAgents'

vi.mock('../../services/externalAgents', () => ({
  listAgentTools: vi.fn(),
  listAgentInvocations: vi.fn(),
  configureExternalAgent: vi.fn(),
  rotateExternalAgent: vi.fn(),
  cleanupExternalAgents: vi.fn(),
  deleteExternalAgent: vi.fn(),
  expireExternalAgent: vi.fn(),
  updateExternalAgentExpiry: vi.fn(),
  createExternalAgent: vi.fn(),
  listExternalAgents: vi.fn(),
  revokeExternalAgent: vi.fn(),
}))
const record = {
  id: 1,
  agent_id: 1,
  domain_id: 2,
  domain_role: 'reader' as const,
  enabled: true,
  permissions: [] as string[],
  name: 'Catalogue assistant',
  description: 'Explore metadata',
  token_prefix: 'mkt_example',
  created_by_id: 7,
  expires_at: null,
  revoked_at: null,
  created_at: '2026-10-21T12:00:00',
  updated_at: '2026-10-21T12:00:00',
}
let wrapper: ReturnType<typeof mount> | undefined
beforeEach(() => {
  // Use native dialog stand-ins only for DOM unit tests; Playwright covers actual focus behavior.
  HTMLDialogElement.prototype.showModal = vi.fn()
  HTMLDialogElement.prototype.close = vi.fn()
  vi.mocked(listExternalAgents).mockResolvedValue([])
  vi.mocked(listDomains).mockResolvedValue([
    {
      id: 2,
      name: 'Customer',
      description: '',
      functional_owner_id: 7,
      parent_domain_id: null,
      icon: 'network',
    },
  ])
  vi.mocked(listAgentTools).mockResolvedValue([
    {
      name: 'use_case_create',
      label: 'Create use case',
      description:
        'Create a Use Case in the assigned domain with an existing human owner. Requires Steward or Lead Data Steward role.',
      available: true,
    },
    {
      name: 'data_product_list_access_requests',
      label: 'Get access request status',
      description: 'Read only this agent’s own requests.',
      available: true,
    },
    {
      name: 'cde_search',
      label: 'Search critical data elements',
      description:
        'Read-only CDE search in the assigned designation domain. Enterprise and cross-domain CDEs are excluded.',
      available: true,
    },
    {
      name: 'data_management_list_governance_gaps',
      label: 'Find governance gaps',
      description: 'Read-only governance checks across all domains.',
      available: true,
    },
    ...['business_term_get', 'use_case_get', 'data_asset_get', 'source_system_get'].map((name) => ({
      name,
      label: name.replace(/_/g, ' '),
      description: 'Read-only metadata across all domains.',
      available: true,
    })),
    {
      name: 'data_management_search',
      label: 'Search marketplace',
      description: 'Read-only discovery across all domains.',
      available: true,
    },
    {
      name: 'data_asset_search',
      label: 'Search assets',
      description: 'Read domain assets',
      available: true,
    },
    {
      name: 'data_product_execute_access_request.submit',
      label: 'Submit access request',
      description: 'Explicit confirmation and product owner approval required',
      available: true,
    },
  ])
  vi.mocked(listAgentInvocations).mockResolvedValue([])
})
afterEach(() => {
  wrapper?.unmount()
  vi.resetAllMocks()
})

async function openExternalAgents() {
  // Credential workflows begin from the same named navigation item used in the browser.
  wrapper = mount(ServerSettingsDialog)
  await flushPromises()
  await wrapper
    .get('aside')
    .findAll('button')
    .find((button) => button.text() === 'External agents')!
    .trigger('click')
  return wrapper
}

it('opens on the overview and navigates to external agents from its directory', async () => {
  // Administrators first receive orientation, then choose a tool without closing Settings.
  wrapper = mount(ServerSettingsDialog)
  await flushPromises()
  expect(wrapper.get('aside [aria-current="page"]').text()).toBe('Overview')
  expect(wrapper.find('[aria-labelledby="settings-overview-title"]').exists()).toBe(true)
  expect(wrapper.get('[aria-labelledby="external-agents-title"]').attributes('style')).toContain(
    'display: none',
  )
  expect(wrapper.text()).not.toContain('Server settings')
  expect(wrapper.get('aside').text()).toContain('External apps')
  expect(wrapper.get('[aria-label="Settings sections"]').text()).toContain('External apps')
  await wrapper
    .get('[aria-label="Settings sections"]')
    .findAll('button')
    .find((button) => button.text() === 'External agents')!
    .trigger('click')
  expect(wrapper.get('aside [aria-current="page"]').text()).toBe('External agents')
  expect(wrapper.get('#external-agents-title').text()).toBe('External agents')
  expect(wrapper.find('[aria-labelledby="settings-overview-title"]').exists()).toBe(false)
  await wrapper
    .get('aside')
    .findAll('button')
    .find((button) => button.text() === 'Overview')!
    .trigger('click')
  expect(wrapper.find('[aria-labelledby="settings-overview-title"]').exists()).toBe(true)
})

describe('server settings credentials', () => {
  it('creates a permanent token, shows it once and confirms revocation', async () => {
    // Permanent lifetime must be explicit and revocation must require a second deliberate action.
    vi.mocked(createExternalAgent).mockResolvedValue({ ...record, token: 'mkt_one_time_secret' })
    wrapper = await openExternalAgents()
    expect(wrapper.text()).toContain('No external agents yet')
    // The empty directory keeps its decorative agent icon without an unresolved Vue component.
    expect(wrapper.get('.settings-empty svg').attributes('aria-hidden')).toBe('true')
    await wrapper.get('#agent-name').setValue(record.name)
    await wrapper.get('#agent-description').setValue(record.description)
    wrapper
      .findAllComponents(AppSelect)
      .find((select) => select.find('#agent-domain').exists())!
      .vm.$emit('update:modelValue', 2)
    await wrapper.get('#agent-lifetime').setValue('permanent')
    await wrapper.get('form').trigger('submit')
    await flushPromises()
    expect(createExternalAgent).toHaveBeenCalledWith({
      name: record.name,
      description: record.description,
      expires_at: null,
      domain_id: 2,
      domain_role: 'reader',
      enabled: true,
      permissions: [],
    })
    expect(wrapper.text()).toContain('mkt_one_time_secret')
    await wrapper
      .findAll('button')
      .find((button) => button.text() === 'Dismiss token')!
      .trigger('click')
    expect(wrapper.text()).not.toContain('mkt_one_time_secret')
    await wrapper
      .findAll('button')
      .find((button) => button.text() === 'Revoke')!
      .trigger('click')
    expect(revokeExternalAgent).not.toHaveBeenCalled()
    await wrapper
      .findAll('button')
      .find((button) => button.text() === 'Confirm revoke')!
      .trigger('click')
    await flushPromises()
    expect(revokeExternalAgent).toHaveBeenCalledWith(1)
    expect(wrapper.text()).toContain('Revoked')
  })
  it('sends the selected local expiry as UTC', async () => {
    // External agents receive the same expiry instant regardless of administrator timezone.
    vi.mocked(createExternalAgent).mockResolvedValue({ ...record, token: 'mkt_temporary' })
    wrapper = await openExternalAgents()
    await wrapper.get('#agent-name').setValue(record.name)
    await wrapper.get('#agent-description').setValue(record.description)
    wrapper
      .findAllComponents(AppSelect)
      .find((select) => select.find('#agent-domain').exists())!
      .vm.$emit('update:modelValue', 2)
    await wrapper.get('#agent-expiry').setValue('2099-01-01T12:00')
    await wrapper.get('form').trigger('submit')
    await flushPromises()
    expect(createExternalAgent).toHaveBeenCalledWith(
      expect.objectContaining({ expires_at: new Date('2099-01-01T12:00').toISOString() }),
    )
  })
  it('retries failed inventory loads and surfaces creation errors', async () => {
    // A failed load must not look like a successfully loaded empty inventory.
    vi.mocked(listExternalAgents).mockRejectedValueOnce(new Error('Unavailable'))
    wrapper = await openExternalAgents()
    expect(wrapper.get('[role="alert"]').text()).toContain('could not be loaded')
    await wrapper
      .findAll('button')
      .find((button) => button.text() === 'Retry loading agents')!
      .trigger('click')
    await flushPromises()
    expect(wrapper.text()).toContain('No external agents yet')
    vi.mocked(createExternalAgent).mockRejectedValueOnce(new Error('Expiry must be in the future'))
    await wrapper.get('#agent-lifetime').setValue('permanent')
    await wrapper.get('form').trigger('submit')
    await flushPromises()
    expect(wrapper.get('[role="alert"]').text()).toContain('Expiry must be in the future')
  })
})

it('edits expiry, expires immediately, and deletes an entry after confirmation', async () => {
  // Lifecycle controls preserve inactive credentials until deletion is explicitly confirmed.
  vi.mocked(listExternalAgents).mockResolvedValue([{ ...record }])
  vi.mocked(updateExternalAgentExpiry).mockResolvedValue({
    ...record,
    expires_at: '2099-01-01T12:00:00',
  })
  vi.mocked(expireExternalAgent).mockResolvedValue({ ...record, expires_at: '2000-01-01T00:00:00' })
  wrapper = await openExternalAgents()
  const click = async (label: string) => {
    // Use visible action names to keep the test aligned with administrator behavior.
    await wrapper!
      .findAll('button')
      .find((button) => button.text() === label)!
      .trigger('click')
    await flushPromises()
  }
  await click('Change expiry')
  await wrapper.get('#edit-lifetime-1').setValue('temporary')
  await wrapper.get('#edit-expiry-1').setValue('2099-01-01T12:00')
  await wrapper.get('form[aria-label="Change expiry for Catalogue assistant"]').trigger('submit')
  await flushPromises()
  expect(updateExternalAgentExpiry).toHaveBeenCalledWith(1, {
    expires_at: new Date('2099-01-01T12:00').toISOString(),
  })
  await click('Expire now')
  expect(expireExternalAgent).not.toHaveBeenCalled()
  await click('Confirm expire')
  expect(expireExternalAgent).toHaveBeenCalledWith(1)
  expect(wrapper.findAll('h5')[0].text()).toContain('Expired')
  expect(wrapper.findAll('button').some((button) => button.text() === 'Change expiry')).toBe(false)
  await click('Delete entry')
  expect(deleteExternalAgent).not.toHaveBeenCalled()
  await click('Cancel')
  await click('Delete entry')
  await click('Confirm delete')
  expect(deleteExternalAgent).toHaveBeenCalledWith(1)
  expect(wrapper.text()).toContain('No external agents yet')
})

it('cleans up only inactive entries and preserves the inventory after errors', async () => {
  // Failed lifecycle requests retain records and offer a safe retry.
  const revoked = { ...record, id: 2, name: 'Old assistant', revoked_at: '2026-01-01T00:00:00' }
  vi.mocked(listExternalAgents).mockResolvedValue([{ ...record }, revoked])
  vi.mocked(cleanupExternalAgents)
    .mockRejectedValueOnce(new Error('Cleanup unavailable'))
    .mockResolvedValue([{ ...record }])
  wrapper = await openExternalAgents()
  const click = async (label: string) => {
    // Confirm only the requested cleanup; active credentials remain available.
    await wrapper!
      .findAll('button')
      .find((button) => button.text() === label)!
      .trigger('click')
    await flushPromises()
  }
  await click('Clean up inactive entries')
  expect(cleanupExternalAgents).not.toHaveBeenCalled()
  await click('Confirm cleanup')
  expect(wrapper.get('[role="alert"]').text()).toContain('Cleanup unavailable')
  expect(wrapper.findAll('article')).toHaveLength(2)
  await click('Confirm cleanup')
  expect(wrapper.findAll('article')).toHaveLength(1)
  expect(wrapper.findAll('article')[0].text()).toContain('Catalogue assistant')
  expect(
    wrapper
      .findAll('button')
      .find((button) => button.text() === 'Clean up inactive entries')!
      .attributes('disabled'),
  ).toBeDefined()
})

it('requires explicit grants and edits authority independently of credential lifetime', async () => {
  // Role and domain are persisted with explicit grants, including confirmed access requests.
  vi.mocked(listExternalAgents).mockResolvedValue([record])
  vi.mocked(configureExternalAgent).mockResolvedValue({
    ...record,
    permissions: ['data_asset_search'],
  })
  wrapper = await openExternalAgents()
  expect(wrapper.get<HTMLInputElement>('#agent-data_asset_search').element.checked).toBe(false)
  expect(
    wrapper.get<HTMLInputElement>('#agent-data_product_execute_access_request\\.submit').element
      .disabled,
  ).toBe(false)
  await wrapper
    .findAll('button')
    .find((button) => button.text() === 'Configure access')!
    .trigger('click')
  wrapper
    .findAllComponents(AppSelect)
    .find((select) => select.find('#edit-1-role').exists())!
    .vm.$emit('update:modelValue', 'lead_data_steward')
  await flushPromises()
  await wrapper.get('#edit-1-data_asset_search').setValue(true)
  await wrapper.get('.settings-configuration').trigger('submit')
  await flushPromises()
  expect(configureExternalAgent).toHaveBeenCalledWith(1, {
    name: record.name,
    description: record.description,
    domain_id: 2,
    domain_role: 'lead_data_steward',
    enabled: true,
    permissions: ['data_asset_search'],
  })
})

it('describes cross-domain discovery and requires an explicit marketplace search grant', async () => {
  // Administrators can distinguish global discovery from domain-bound detail tools before granting access.
  vi.mocked(listExternalAgents).mockResolvedValue([record])
  vi.mocked(configureExternalAgent).mockResolvedValue({
    ...record,
    permissions: [
      'business_term_get',
      'data_asset_get',
      'data_management_search',
      'source_system_get',
      'use_case_get',
    ],
  })
  wrapper = await openExternalAgents()
  await wrapper.get('button[aria-label="View Search marketplace details"]').trigger('click')
  expect(wrapper.get('.mcp-tool-details').text()).toContain(
    'Read-only discovery across all domains.',
  )
  expect(wrapper.get<HTMLInputElement>('#agent-data_management_search').element.checked).toBe(false)
  await wrapper
    .findAll('button')
    .find((button) => button.text() === 'Configure access')!
    .trigger('click')
  for (const name of [
    'data_management_search',
    'business_term_get',
    'use_case_get',
    'data_asset_get',
    'source_system_get',
  ])
    await wrapper.get(`#edit-1-${name}`).setValue(true)
  await wrapper.get('.settings-configuration').trigger('submit')
  await flushPromises()
  expect(configureExternalAgent).toHaveBeenCalledWith(
    1,
    expect.objectContaining({
      permissions: [
        'business_term_get',
        'data_asset_get',
        'data_management_search',
        'source_system_get',
        'use_case_get',
      ],
    }),
  )
})

it('requires an explicit global governance gap discovery grant', async () => {
  // Governance agents receive read-only gap discovery without changing their domain role or credential lifetime.
  vi.mocked(listExternalAgents).mockResolvedValue([record])
  vi.mocked(configureExternalAgent).mockResolvedValue({
    ...record,
    permissions: ['data_management_list_governance_gaps'],
  })
  wrapper = await openExternalAgents()
  expect(
    wrapper.get<HTMLInputElement>('#agent-data_management_list_governance_gaps').element.checked,
  ).toBe(false)
  await wrapper
    .findAll('button')
    .find((button) => button.text() === 'Configure access')!
    .trigger('click')
  await wrapper.get('#edit-1-data_management_list_governance_gaps').setValue(true)
  await wrapper.get('.settings-configuration').trigger('submit')
  await flushPromises()
  expect(configureExternalAgent).toHaveBeenCalledWith(
    1,
    expect.objectContaining({ permissions: ['data_management_list_governance_gaps'] }),
  )
})

it('keeps Use Case creation default denied and saves an explicit stewardship grant', async () => {
  // Creation is separately authorized; reading a Use Case never enables writes.
  vi.mocked(listExternalAgents).mockResolvedValue([record])
  vi.mocked(configureExternalAgent).mockResolvedValue({
    ...record,
    domain_role: 'steward',
    permissions: ['use_case_create'],
  })
  wrapper = await openExternalAgents()
  expect(wrapper.get<HTMLInputElement>('#agent-use_case_create').element.checked).toBe(false)
  await wrapper.get('button[aria-label="View Create use case details"]').trigger('click')
  expect(wrapper.get('.mcp-tool-details').text()).toContain('Steward')
  await wrapper
    .findAll('button')
    .find((button) => button.text() === 'Configure access')!
    .trigger('click')
  expect(wrapper.get<HTMLInputElement>('#edit-1-use_case_create').element.checked).toBe(false)
  const role = wrapper
    .findAllComponents(AppSelect)
    .find((select) => select.find('#edit-1-role').exists())!
  role.vm.$emit('update:modelValue', 'steward')
  await flushPromises()
  await wrapper.get('#edit-1-use_case_create').setValue(true)
  vi.mocked(listExternalAgents).mockResolvedValue([
    { ...record, domain_role: 'steward', permissions: ['use_case_create'] },
  ])
  await wrapper.get('.settings-configuration').trigger('submit')
  await flushPromises()
  expect(configureExternalAgent).toHaveBeenCalledWith(
    1,
    expect.objectContaining({ domain_role: 'steward', permissions: ['use_case_create'] }),
  )
  await wrapper
    .findAll('button')
    .find((button) => button.text() === 'Configure access')!
    .trigger('click')
  expect(wrapper.get<HTMLInputElement>('#edit-1-use_case_create').element.checked).toBe(true)
  await wrapper.get('#edit-1-use_case_create').setValue(false)
  await wrapper.get('.settings-configuration').trigger('submit')
  await flushPromises()
  expect(configureExternalAgent).toHaveBeenLastCalledWith(
    1,
    expect.objectContaining({ permissions: [] }),
  )
})

it('keeps access request status default denied and saves its own-caller grant', async () => {
  // Request history is a separate read permission configured only in administrator Settings.
  vi.mocked(listExternalAgents).mockResolvedValue([record])
  vi.mocked(configureExternalAgent).mockResolvedValue({
    ...record,
    permissions: ['data_product_list_access_requests'],
  })
  wrapper = await openExternalAgents()
  expect(
    wrapper.get<HTMLInputElement>('#agent-data_product_list_access_requests').element.checked,
  ).toBe(false)
  await wrapper.get('button[aria-label="View Get access request status details"]').trigger('click')
  expect(wrapper.get('.mcp-tool-details').text()).toContain('this agent’s own requests')
  await wrapper
    .findAll('button')
    .find((button) => button.text() === 'Configure access')!
    .trigger('click')
  await wrapper.get('#edit-1-data_product_list_access_requests').setValue(true)
  await wrapper.get('.settings-configuration').trigger('submit')
  await flushPromises()
  expect(configureExternalAgent).toHaveBeenCalledWith(
    1,
    expect.objectContaining({ permissions: ['data_product_list_access_requests'] }),
  )
})

it('lists CDE search unchecked and persists its explicit read grant', async () => {
  // Newly registered tools never silently expand an existing external agent's authority.
  vi.mocked(listExternalAgents).mockResolvedValue([record])
  vi.mocked(configureExternalAgent).mockResolvedValue({
    ...record,
    permissions: ['cde_search'],
  })
  wrapper = await openExternalAgents()
  expect(wrapper.get<HTMLInputElement>('#agent-cde_search').element.checked).toBe(false)
  await wrapper
    .get('button[aria-label="View Search critical data elements details"]')
    .trigger('click')
  expect(wrapper.get('.mcp-tool-details').text()).toContain(
    'Enterprise and cross-domain CDEs are excluded',
  )
  await wrapper
    .findAll('button')
    .find((button) => button.text() === 'Configure access')!
    .trigger('click')
  await wrapper.get('#edit-1-cde_search').setValue(true)
  await wrapper.get('.settings-configuration').trigger('submit')
  await flushPromises()
  expect(configureExternalAgent).toHaveBeenCalledWith(
    1,
    expect.objectContaining({ permissions: ['cde_search'] }),
  )
})

it('retains the exact failed-save draft and prevents duplicate submissions', async () => {
  // One pending configuration request owns the form; a failure cannot discard local grants.
  vi.mocked(listExternalAgents).mockResolvedValue([record])
  let rejectSave!: (error: Error) => void
  vi.mocked(configureExternalAgent).mockImplementation(
    () =>
      new Promise((_resolve, reject) => {
        rejectSave = reject
      }),
  )
  wrapper = await openExternalAgents()
  await wrapper
    .findAll('button')
    .find((button) => button.text() === 'Configure access')!
    .trigger('click')
  await wrapper.get('#edit-1-data_asset_search').setValue(true)
  await wrapper.get('.settings-configuration').trigger('submit')
  await wrapper.get('.settings-configuration').trigger('submit')
  expect(configureExternalAgent).toHaveBeenCalledTimes(1)
  rejectSave(new Error('Configuration unavailable'))
  await flushPromises()
  expect(wrapper.get('[role="alert"]').text()).toContain('Configuration unavailable')
  expect(wrapper.get<HTMLInputElement>('#edit-1-data_asset_search').element.checked).toBe(true)
  expect(wrapper.find('.settings-configuration').exists()).toBe(true)
})

it('asks before discarding pending permissions and cancel never writes', async () => {
  // Reuse the same discard decision as navigation and browser reload, rather than another confirmation model.
  const { unsavedDecision, resolveUnsavedDecision } =
    await import('../../composables/useUnsavedChanges')
  vi.mocked(listExternalAgents).mockResolvedValue([record])
  wrapper = await openExternalAgents()
  await wrapper
    .findAll('button')
    .find((button) => button.text() === 'Configure access')!
    .trigger('click')
  await wrapper.get('#edit-1-data_asset_search').setValue(true)
  await wrapper.find('.settings-editor-footer .button-secondary').trigger('click')
  expect(unsavedDecision.value).not.toBeNull()
  resolveUnsavedDecision(false)
  await flushPromises()
  expect(wrapper.get<HTMLInputElement>('#edit-1-data_asset_search').element.checked).toBe(true)
  await wrapper.find('.settings-editor-footer .button-secondary').trigger('click')
  resolveUnsavedDecision(true)
  await flushPromises()
  expect(configureExternalAgent).not.toHaveBeenCalled()
  expect(wrapper.find('.settings-configuration').exists()).toBe(false)
  await wrapper
    .findAll('button')
    .find((button) => button.text() === 'Configure access')!
    .trigger('click')
  expect(wrapper.get<HTMLInputElement>('#edit-1-data_asset_search').element.checked).toBe(false)
})

it('keeps active-section navigation harmless and actually discards an abandoned creation draft', async () => {
  // A confirmed discard must not silently retain uncommitted grants as a clean form.
  const { unsavedDecision, resolveUnsavedDecision } =
    await import('../../composables/useUnsavedChanges')
  wrapper = await openExternalAgents()
  await wrapper.get('#agent-name').setValue('Uncommitted agent')
  await wrapper.get('#agent-data_asset_search').setValue(true)
  const navigation = wrapper.get('aside')
  await navigation
    .findAll('button')
    .find((button) => button.text() === 'External agents')!
    .trigger('click')
  expect(unsavedDecision.value).toBeNull()
  expect(wrapper.get<HTMLInputElement>('#agent-data_asset_search').element.checked).toBe(true)
  await navigation
    .findAll('button')
    .find((button) => button.text() === 'Overview')!
    .trigger('click')
  expect(unsavedDecision.value).not.toBeNull()
  resolveUnsavedDecision(true)
  await flushPromises()
  await navigation
    .findAll('button')
    .find((button) => button.text() === 'External agents')!
    .trigger('click')
  expect(wrapper.get<HTMLInputElement>('#agent-name').element.value).toBe('')
  expect(wrapper.get<HTMLInputElement>('#agent-data_asset_search').element.checked).toBe(false)
  expect(createExternalAgent).not.toHaveBeenCalled()
})
