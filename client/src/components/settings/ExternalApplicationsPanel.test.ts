import { enableAutoUnmount, flushPromises, mount } from '@vue/test-utils'
import { afterEach, beforeEach, expect, it, vi } from 'vitest'
import ExternalApplicationsPanel from './ExternalApplicationsPanel.vue'
import AppSelect from '../shared/AppSelect.vue'
import { listDomains } from '../../services/domains'
import * as api from '../../services/externalApplications'
import type { ExternalApplicationRead } from '../../services/generated/external_application_read'

vi.mock('../../services/domains', () => ({ listDomains: vi.fn() }))
vi.mock('../../services/externalApplications', () => ({
  listExternalApplications: vi.fn(),
  createExternalApplication: vi.fn(),
  updateExternalApplication: vi.fn(),
  deleteExternalApplication: vi.fn(),
  generateApplicationToken: vi.fn(),
  rotateApplicationToken: vi.fn(),
  updateApplicationTokenExpiry: vi.fn(),
  expireApplicationToken: vi.fn(),
  revokeApplicationToken: vi.fn(),
  deleteApplicationToken: vi.fn(),
}))
enableAutoUnmount(afterEach)
const application: ExternalApplicationRead = {
  id: 4,
  name: 'Portfolio pipeline',
  description: 'Publish governed products',
  domain_id: 2,
  enabled: true,
  access: 'data_product_publication',
  tokens: [],
  created_at: '2026-11-01T10:00:00',
  updated_at: '2026-11-01T10:00:00',
}
const token = {
  id: 9,
  token_prefix: 'mkt_prefix',
  created_by_id: 1,
  expires_at: '2099-01-01T00:00:00',
  revoked_at: null,
  created_at: '2026-11-01T10:00:00',
  updated_at: '2026-11-01T10:00:00',
}

beforeEach(() => {
  // Domain options come from the same catalogue used by the existing agent form.
  vi.mocked(listDomains).mockResolvedValue([
    { id: 2, name: 'Finance', description: '', functional_owner_id: 1, icon: 'network' },
  ])
  vi.mocked(api.listExternalApplications).mockResolvedValue([])
})
afterEach(() => vi.resetAllMocks())

it('shows an isolated empty application registry without MCP or role selectors', async () => {
  const wrapper = mount(ExternalApplicationsPanel)
  await flushPromises()
  expect(wrapper.text()).toContain('No external applications yet')
  expect(wrapper.text()).toContain('Data Product publication API')
  expect(wrapper.find('.mcp-permissions').exists()).toBe(false)
  expect(wrapper.find('#agent-role').exists()).toBe(false)
  await wrapper.get('form').trigger('submit')
  expect(wrapper.get('[role="alert"]').text()).toContain('accountable Data Domain')
  expect(api.createExternalApplication).not.toHaveBeenCalled()
})

it('retains application input after a rejected save and prevents duplicate submissions', async () => {
  const wrapper = mount(ExternalApplicationsPanel)
  await flushPromises()
  await wrapper.get('#external-application-name').setValue('Authored pipeline')
  await wrapper.get('#external-application-description').setValue('Authored purpose')
  wrapper.findComponent(AppSelect).vm.$emit('update:modelValue', 2)
  let reject!: (reason: Error) => void
  vi.mocked(api.createExternalApplication).mockImplementation(
    () =>
      new Promise((_resolve, fail) => {
        reject = fail
      }),
  )
  await wrapper.get('form').trigger('submit')
  await wrapper.get('form').trigger('submit')
  expect(api.createExternalApplication).toHaveBeenCalledTimes(1)
  expect(api.createExternalApplication).toHaveBeenCalledWith({
    name: 'Authored pipeline',
    description: 'Authored purpose',
    domain_id: 2,
    enabled: true,
    scan_permissions: [],
  })
  reject(new Error('Select an existing Data Domain'))
  await flushPromises()
  expect(wrapper.get('#external-application-name').element).toHaveProperty(
    'value',
    'Authored pipeline',
  )
  expect(wrapper.get('[role="alert"]').text()).toContain('Select an existing')
})

it('edits scanning grants independently and preserves them in the saved registration', async () => {
  // Existing tokens gain scanning only after an administrator explicitly saves the selected operations.
  vi.mocked(api.listExternalApplications).mockResolvedValue([
    { ...application, scan_permissions: ['catalog_scan_scope_read'] },
  ])
  vi.mocked(api.updateExternalApplication).mockResolvedValue(application)
  const wrapper = mount(ExternalApplicationsPanel)
  await flushPromises()
  const edit = wrapper.findAll('button').find((button) => button.text() === 'Edit application')!
  await edit.trigger('click')
  await flushPromises()
  expect(wrapper.get('input[value="catalog_scan_scope_read"]').element).toHaveProperty(
    'checked',
    true,
  )
  expect(wrapper.get('input[value="catalog_scan_submit"]').element).toHaveProperty('checked', false)
  await wrapper.get('input[value="catalog_scan_submit"]').setValue(true)
  expect(wrapper.get('input[value="data_quality_scan_submit"]').element).toHaveProperty(
    'checked',
    false,
  )
  await wrapper.get('input[value="data_quality_scan_submit"]').setValue(true)
  expect(wrapper.get('input[value="data_quality_result_publish"]').element).toHaveProperty(
    'checked',
    false,
  )
  await wrapper.get('input[value="data_quality_check_create"]').setValue(true)
  await wrapper.get('input[value="data_quality_result_publish"]').setValue(true)
  await wrapper.get('form').trigger('submit')
  await flushPromises()
  expect(api.updateExternalApplication).toHaveBeenCalledWith(application.id, {
    name: application.name,
    description: application.description,
    domain_id: application.domain_id,
    enabled: true,
    scan_permissions: [
      'catalog_scan_scope_read',
      'catalog_scan_submit',
      'data_quality_scan_submit',
      'data_quality_check_create',
      'data_quality_result_publish',
    ],
  })
})

it('registers independently, then reveals a generated secret only in component memory', async () => {
  const wrapper = mount(ExternalApplicationsPanel)
  await flushPromises()
  vi.mocked(api.createExternalApplication).mockResolvedValue(application)
  await wrapper.get('#external-application-name').setValue(application.name)
  await wrapper.get('#external-application-description').setValue(application.description)
  wrapper.findComponent(AppSelect).vm.$emit('update:modelValue', 2)
  await wrapper.get('form').trigger('submit')
  await flushPromises()
  expect(api.generateApplicationToken).not.toHaveBeenCalled()
  const generate = wrapper.findAll('button').find((button) => button.text() === 'Generate token')!
  await generate.trigger('click')
  await wrapper.get('#application-token-expiry').setValue('2099-01-01T00:00')
  vi.mocked(api.generateApplicationToken).mockResolvedValue({
    ...token,
    token: 'mkt_one_time_secret',
  })
  vi.mocked(api.listExternalApplications).mockResolvedValue([{ ...application, tokens: [token] }])
  await wrapper.get('.settings-expiry-editor').trigger('submit')
  await flushPromises()
  expect(api.generateApplicationToken).toHaveBeenCalledWith(4, {
    expires_at: new Date('2099-01-01T00:00').toISOString(),
  })
  expect(wrapper.get('.settings-secret').text()).toContain('mkt_one_time_secret')
  expect(wrapper.get('.application-token').text()).not.toContain('mkt_one_time_secret')
  expect(localStorage.getItem('mkt_one_time_secret')).toBeNull()
  await wrapper
    .findAll('button')
    .find((button) => button.text() === 'Dismiss token')!
    .trigger('click')
  expect(wrapper.find('.settings-secret').exists()).toBe(false)
})

it('edits the stable application and confirms deletion without a tool-grant form', async () => {
  vi.mocked(api.listExternalApplications).mockResolvedValue([application])
  vi.mocked(api.updateExternalApplication).mockResolvedValue({ ...application, enabled: false })
  const wrapper = mount(ExternalApplicationsPanel)
  await flushPromises()
  await wrapper
    .findAll('button')
    .find((button) => button.text() === 'Edit application')!
    .trigger('click')
  await wrapper.get('#external-application-enabled').setValue(false)
  await wrapper.get('form').trigger('submit')
  await flushPromises()
  expect(api.updateExternalApplication).toHaveBeenCalledWith(
    4,
    expect.objectContaining({ enabled: false }),
  )
  await wrapper
    .findAll('button')
    .find((button) => button.text() === 'Delete application')!
    .trigger('click')
  expect(api.deleteExternalApplication).not.toHaveBeenCalled()
  await wrapper
    .findAll('button')
    .find((button) => button.text() === 'Confirm delete')!
    .trigger('click')
  await flushPromises()
  expect(api.deleteExternalApplication).toHaveBeenCalledWith(4)
})
