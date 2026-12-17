import { flushPromises, mount } from '@vue/test-utils'
import { afterEach, beforeEach, expect, it, vi } from 'vitest'
import ServerSettingsDialog from './ServerSettingsDialog.vue'
import AgentAuthorityFields from './AgentAuthorityFields.vue'
import MarketplaceConfirmationDialog from '../shared/MarketplaceConfirmationDialog.vue'
import { resolveUnsavedDecision, unsavedDecision } from '../../composables/useUnsavedChanges'
import * as api from '../../services/externalAgents'
import { listDomains } from '../../services/domains'
import type { ExternalAgentRead } from '../../services/generated/external_agent_read'

vi.mock('../../services/domains', () => ({ listDomains: vi.fn() }))
vi.mock('../../services/externalAgents', () => ({
  listAgentRegistrations: vi.fn(),
  registerExternalAgent: vi.fn(),
  updateAgentRegistration: vi.fn(),
  archiveAgentRegistration: vi.fn(),
  generateRegisteredAgentCredential: vi.fn(),
  listAgentTools: vi.fn(),
  listAgentInvocations: vi.fn(),
  rotateExternalAgent: vi.fn(),
  revokeExternalAgent: vi.fn(),
  expireExternalAgent: vi.fn(),
  deleteExternalAgent: vi.fn(),
  updateExternalAgentExpiry: vi.fn(),
  cleanupExternalAgents: vi.fn(),
}))
const token = {
  id: 11,
  agent_id: 7,
  name: 'Catalogue assistant',
  description: 'Metadata',
  domain_id: 2,
  domain_role: 'reader' as const,
  enabled: true,
  permissions: [],
  token_prefix: 'mkt_example',
  created_by_id: 1,
  expires_at: null,
  revoked_at: null,
  created_at: '2026-12-16T12:00:00',
  updated_at: '2026-12-16T12:00:00',
}
const agent: ExternalAgentRead = {
  id: 7,
  name: 'Catalogue assistant',
  description: 'Metadata',
  domain_id: 2,
  domain_role: 'reader',
  enabled: true,
  permissions: [],
  created_by_id: 1,
  created_at: token.created_at,
  updated_at: token.updated_at,
  tokens: [],
}
let records: ExternalAgentRead[]
let wrapper: ReturnType<typeof mount>
beforeEach(() => {
  // Native modal rendering is checked in Playwright; these unit tests retain explicit decisions.
  HTMLDialogElement.prototype.showModal = vi.fn()
  HTMLDialogElement.prototype.close = vi.fn()
  records = []
  vi.mocked(listDomains).mockResolvedValue([
    { id: 2, name: 'Finance', description: '', functional_owner_id: 1, icon: null },
  ])
  vi.mocked(api.listAgentRegistrations).mockImplementation(async () => records)
  vi.mocked(api.listAgentInvocations).mockResolvedValue([])
  vi.mocked(api.listAgentTools).mockResolvedValue(
    [
      'data_asset_get',
      'data_asset_search',
      'use_case_create',
      'data_product_list_access_requests',
      'cde_search',
      'data_management_list_governance_gaps',
      'data_management_search',
      'business_term_get',
    ].map((name) => ({
      name,
      label: name,
      description: 'Checked metadata',
      available: true,
      permission_type: 'read',
    })),
  )
  vi.mocked(api.registerExternalAgent).mockImplementation(async (data) => {
    const result = {
      ...agent,
      ...data,
      domain_id: data.domain_id,
      domain_role: data.domain_role ?? 'reader',
      enabled: data.enabled ?? true,
      permissions: data.permissions ?? [],
      tokens: [],
    }
    records = [result]
    return result
  })
  vi.mocked(api.updateAgentRegistration).mockImplementation(async (id, data) => {
    const result = {
      ...agent,
      ...data,
      id,
      domain_id: data.domain_id,
      domain_role: data.domain_role ?? 'reader',
      enabled: data.enabled ?? true,
      permissions: data.permissions ?? [],
    }
    records = [result]
    return result
  })
  vi.mocked(api.generateRegisteredAgentCredential).mockImplementation(async () => {
    records = [{ ...agent, tokens: [token] }]
    return { ...token, token: 'fixture-only-new-secret' }
  })
  vi.mocked(api.archiveAgentRegistration).mockImplementation(async () => {
    records = []
  })
})
afterEach(() => {
  resolveUnsavedDecision(false)
  wrapper?.unmount()
  vi.resetAllMocks()
})
async function open() {
  // Exercise the real Settings dispatcher and the registration panel together.
  wrapper = mount(ServerSettingsDialog, { global: { stubs: { Teleport: true } } })
  await button('External agents').trigger('click')
  await flushPromises()
}
function button(text: string) {
  // Use visible labels so regression tests protect the administrator's actual actions.
  return wrapper.findAll('button').find((item) => item.text() === text)!
}
async function fill() {
  await wrapper.get('#registered-agent-name').setValue(agent.name)
  await wrapper.get('#registered-agent-description').setValue(agent.description)
  wrapper.getComponent(AgentAuthorityFields).vm.$emit('update:modelValue', {
    domain_id: 2,
    domain_role: 'reader',
    enabled: true,
    permissions: [],
  })
  await flushPromises()
}
async function confirm() {
  wrapper
    .findAllComponents(MarketplaceConfirmationDialog)
    .find((item) => item.props('open'))!
    .vm.$emit('decide', true)
  await flushPromises()
}
it('opens on Overview and loads registrations only after navigating to External agents', async () => {
  wrapper = mount(ServerSettingsDialog)
  await flushPromises()
  expect(wrapper.get('aside [aria-current="page"]').text()).toBe('Overview')
  expect(api.listAgentRegistrations).not.toHaveBeenCalled()
  await button('External agents').trigger('click')
  await flushPromises()
  expect(wrapper.text()).toContain('No external agents yet')
})
it.each(['reader', 'steward', 'lead_data_steward'] as const)(
  'registers a %s with no implicit grants or credential',
  async (role) => {
    await open()
    await fill()
    wrapper.getComponent(AgentAuthorityFields).vm.$emit('update:modelValue', {
      domain_id: 2,
      domain_role: role,
      enabled: true,
      permissions: [],
    })
    await wrapper.get('form[aria-labelledby="agent-form-title"]').trigger('submit')
    await flushPromises()
    expect(api.registerExternalAgent).toHaveBeenCalledWith(
      expect.objectContaining({ name: agent.name, domain_role: role, permissions: [] }),
    )
    expect(api.generateRegisteredAgentCredential).not.toHaveBeenCalled()
    expect(wrapper.text()).toContain('No credentials issued.')
  },
)
it.each([
  'data_asset_get',
  'data_asset_search',
  'use_case_create',
  'data_product_list_access_requests',
  'cde_search',
  'data_management_list_governance_gaps',
  'data_management_search',
  'business_term_get',
])('requires deliberate selection of %s', async (code) => {
  await open()
  await fill()
  const checkbox = wrapper.get<HTMLInputElement>(`input[id="registered-agent-${code}"]`)
  expect(checkbox.element.checked).toBe(false)
  await checkbox.setValue(true)
  await wrapper.get('form[aria-labelledby="agent-form-title"]').trigger('submit')
  await flushPromises()
  expect(api.registerExternalAgent).toHaveBeenCalledWith(
    expect.objectContaining({ permissions: [code] }),
  )
})
it('edits existing authority without filling prerequisites or changing credential lifetime', async () => {
  records = [{ ...agent, permissions: ['data_product_create_publication_draft'], tokens: [token] }]
  await open()
  await button('Configure access').trigger('click')
  await flushPromises()
  await wrapper.get('form[aria-labelledby="agent-form-title"]').trigger('submit')
  await flushPromises()
  expect(api.updateAgentRegistration).toHaveBeenCalledWith(
    7,
    expect.objectContaining({ permissions: ['data_product_create_publication_draft'] }),
  )
  expect(api.updateExternalAgentExpiry).not.toHaveBeenCalled()
})
it.each(['permanent', 'temporary'])(
  'issues a separate %s credential and displays its secret once',
  async (lifetime) => {
    records = [agent]
    await open()
    await button('Generate credential').trigger('click')
    await wrapper.get('#agent-credential-lifetime').setValue(lifetime)
    if (lifetime === 'temporary')
      await wrapper.get('#agent-credential-expiry').setValue('2099-01-01T12:00')
    await wrapper.get('form[aria-label="Agent credential lifetime"]').trigger('submit')
    await flushPromises()
    expect(api.generateRegisteredAgentCredential).toHaveBeenCalledWith(7, {
      expires_at: lifetime === 'permanent' ? null : new Date('2099-01-01T12:00').toISOString(),
    })
    expect(wrapper.text()).toContain('fixture-only-new-secret')
    await button('Dismiss token').trigger('click')
    expect(wrapper.text()).not.toContain('fixture-only-new-secret')
  },
)
it.each([
  ['Revoke', 'revokeExternalAgent'],
  ['Expire now', 'expireExternalAgent'],
  ['Delete entry', 'deleteExternalAgent'],
] as const)('confirms %s against the credential ID', async (label, operation) => {
  records = [{ ...agent, tokens: [token] }]
  await open()
  await button(label).trigger('click')
  expect(api[operation]).not.toHaveBeenCalled()
  await confirm()
  expect(api[operation]).toHaveBeenCalledWith(11)
})
it('rotates a credential without replacing stable identity or grants', async () => {
  records = [{ ...agent, permissions: ['data_asset_get'], tokens: [token] }]
  vi.mocked(api.rotateExternalAgent).mockResolvedValue({
    ...token,
    id: 12,
    token: 'fixture-only-rotated-secret',
  })
  await open()
  await button('Rotate token').trigger('click')
  expect(api.rotateExternalAgent).not.toHaveBeenCalled()
  await confirm()
  expect(api.rotateExternalAgent).toHaveBeenCalledWith(11)
  expect(wrapper.text()).toContain('fixture-only-rotated-secret')
  expect(records[0].id).toBe(7)
  expect(records[0].permissions).toEqual(['data_asset_get'])
})
it('changes expiry separately and prevents reactivation controls for inactive credentials', async () => {
  records = [{ ...agent, tokens: [token, { ...token, id: 12, revoked_at: token.created_at }] }]
  await open()
  expect(wrapper.findAll('button').filter((item) => item.text() === 'Change expiry')).toHaveLength(
    1,
  )
  await button('Change expiry').trigger('click')
  await wrapper.get('#agent-credential-lifetime').setValue('permanent')
  await wrapper.get('form[aria-label="Agent credential lifetime"]').trigger('submit')
  await flushPromises()
  expect(api.updateExternalAgentExpiry).toHaveBeenCalledWith(11, { expires_at: null })
  expect(api.updateAgentRegistration).not.toHaveBeenCalled()
})
it('retains registration and active credentials when explicitly cleaning inactive entries', async () => {
  records = [{ ...agent, tokens: [token] }]
  vi.mocked(api.cleanupExternalAgents).mockResolvedValue([token])
  await open()
  await button('Delete expired and revoked entries').trigger('click')
  expect(api.cleanupExternalAgents).not.toHaveBeenCalled()
  await confirm()
  expect(api.cleanupExternalAgents).toHaveBeenCalledOnce()
  expect(wrapper.text()).toContain('Active credentials and registrations were kept')
})
it('distinguishes inventory errors from an empty registry and supports retry', async () => {
  vi.mocked(api.listAgentRegistrations).mockRejectedValueOnce(new Error('Inventory unavailable'))
  await open()
  expect(wrapper.text()).toContain('Inventory unavailable')
  expect(wrapper.text()).not.toContain('No external agents yet')
  await button('Retry inventory').trigger('click')
  await flushPromises()
  expect(wrapper.text()).toContain('No external agents yet')
})
it('keeps a failed-save draft and serializes repeated submissions', async () => {
  let reject!: (error: Error) => void
  vi.mocked(api.registerExternalAgent).mockImplementation(
    () =>
      new Promise((_resolve, fail) => {
        reject = fail
      }),
  )
  await open()
  await fill()
  await wrapper.get('form').trigger('submit')
  await wrapper.get('form').trigger('submit')
  expect(api.registerExternalAgent).toHaveBeenCalledOnce()
  reject(new Error('Current authority could not be saved'))
  await flushPromises()
  expect(wrapper.get<HTMLInputElement>('#registered-agent-name').element.value).toBe(agent.name)
  expect(wrapper.text()).toContain('Current authority could not be saved')
  // Retrying inventory must not mark an unsaved authority draft as successfully persisted.
  await button('Retry inventory').trigger('click')
  await flushPromises()
  await button('Overview').trigger('click')
  expect(unsavedDecision.value).not.toBeNull()
  resolveUnsavedDecision(false)
  await flushPromises()
})
it('protects unsaved permissions on navigation and cancel never writes', async () => {
  await open()
  await fill()
  await wrapper.get('input[id="registered-agent-data_asset_get"]').setValue(true)
  await button('Overview').trigger('click')
  expect(unsavedDecision.value).not.toBeNull()
  resolveUnsavedDecision(false)
  await flushPromises()
  expect(
    wrapper.get<HTMLInputElement>('input[id="registered-agent-data_asset_get"]').element.checked,
  ).toBe(true)
  await button('Overview').trigger('click')
  resolveUnsavedDecision(true)
  await flushPromises()
  await button('External agents').trigger('click')
  await flushPromises()
  expect(wrapper.get<HTMLInputElement>('#registered-agent-name').element.value).toBe('')
  expect(api.registerExternalAgent).not.toHaveBeenCalled()
})
it('keeps audit load errors separate from registration availability', async () => {
  vi.mocked(api.listAgentInvocations).mockRejectedValue(new Error('Audit unavailable'))
  await open()
  expect(wrapper.text()).toContain('Recent agent activity could not be loaded')
  expect(wrapper.find('form').exists()).toBe(true)
})
