import { flushPromises, mount } from '@vue/test-utils'
import { nextTick } from 'vue'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import AuditLogPanel from './AuditLogPanel.vue'
import AppSelect from '../shared/AppSelect.vue'
import { getAuditLog } from '../../services/auditLog'
import type { AuditLogEntry } from '../../services/generated/audit_log_entry'
import type { AuditLogPage } from '../../services/generated/audit_log_page'

vi.mock('../../services/auditLog', () => ({ getAuditLog: vi.fn() }))
const person: AuditLogEntry = {
  id: 12,
  timestamp: '2026-10-22T10:30:00Z',
  actor_kind: 'user',
  user_id: 7,
  username: 'alex',
  email: 'alex@example.test',
  agent_id: null,
  agent_name: null,
  operation: 'update',
  object_type: 'data_product',
  object_id: '8',
  description: 'update data_product [8]; fields: name',
}
const agent: AuditLogEntry = {
  ...person,
  id: 11,
  actor_kind: 'agent',
  user_id: null,
  username: null,
  email: null,
  agent_id: 42,
  agent_name: 'Catalogue assistant',
  operation: 'create',
}
const snapshot: AuditLogPage = { items: [person, agent], total: 205, offset: 0, limit: 100 }
let wrapper: ReturnType<typeof mount> | undefined
beforeEach(() => {
  // Retain representative human and independent-agent identities in each view fixture.
  vi.mocked(getAuditLog).mockResolvedValue(snapshot)
})
afterEach(() => {
  wrapper?.unmount()
  vi.resetAllMocks()
})
describe('audit log settings', () => {
  it('loads a bounded first page and displays identity, timestamp, action and change details', async () => {
    // The view renders server ordering rather than loading all receipts for client sorting.
    wrapper = mount(AuditLogPanel)
    await flushPromises()
    expect(getAuditLog).toHaveBeenCalledWith({ offset: 0, limit: 100 }, expect.any(AbortSignal))
    expect(wrapper.findAll('tbody tr')).toHaveLength(2)
    expect(wrapper.text()).toContain('alex@example.test')
    expect(wrapper.text()).toContain('Catalogue assistant')
    expect(wrapper.text()).toContain('Agent ID: 42')
    expect(wrapper.find('time').attributes('datetime')).toBe(person.timestamp)
    expect(wrapper.find('th[aria-sort="descending"]').text()).toContain('Timestamp')
    expect(wrapper.find('details').text()).toContain('fields: name')
  })
  it('applies action and actor search on the server, preserves filters across pages and resets offset', async () => {
    // Submitted criteria stay consistent across pages; applying new criteria returns to newest matches.
    wrapper = mount(AuditLogPanel)
    await flushPromises()
    await wrapper.find('button[aria-controls="audit-log-filters"]').trigger('click')
    wrapper.findAllComponents(AppSelect)[0].vm.$emit('update:modelValue', 'update')
    wrapper.findAllComponents(AppSelect)[1].vm.$emit('update:modelValue', 'agent')
    await wrapper.find('#audit-search').setValue('  harvester@example.test  ')
    await wrapper.find('form').trigger('submit')
    await flushPromises()
    expect(getAuditLog).toHaveBeenLastCalledWith(
      {
        offset: 0,
        limit: 100,
        operation: 'update',
        actor_kind: 'agent',
        actor_search: 'harvester@example.test',
      },
      expect.any(AbortSignal),
    )
    vi.mocked(getAuditLog).mockResolvedValue({ ...snapshot, offset: 100 })
    await wrapper
      .findAll('button')
      .find((button) => button.text() === 'Next')!
      .trigger('click')
    await flushPromises()
    expect(getAuditLog).toHaveBeenLastCalledWith(
      {
        offset: 100,
        limit: 100,
        operation: 'update',
        actor_kind: 'agent',
        actor_search: 'harvester@example.test',
      },
      expect.any(AbortSignal),
    )
    await wrapper
      .findAll('button')
      .find((button) => button.text() === 'Reset')!
      .trigger('click')
    await flushPromises()
    expect(getAuditLog).toHaveBeenLastCalledWith(
      { offset: 0, limit: 100, operation: undefined, actor_kind: undefined, actor_search: '' },
      expect.any(AbortSignal),
    )
  })
  it('retains deleted actor IDs and escapes untrusted profile labels', async () => {
    // Missing profiles do not erase retained attribution or become executable markup.
    vi.mocked(getAuditLog).mockResolvedValue({
      ...snapshot,
      items: [
        { ...person, username: null, email: null },
        { ...agent, agent_name: null },
        { ...agent, id: 10, agent_name: '<img src=x onerror=alert(1)>' },
      ],
    })
    wrapper = mount(AuditLogPanel)
    await flushPromises()
    expect(wrapper.text()).toContain('User #7')
    expect(wrapper.text()).toContain('Agent #42')
    expect(wrapper.text()).toContain('<img src=x onerror=alert(1)>')
    expect(wrapper.find('img').exists()).toBe(false)
  })
  it('offers retry on failures and distinguishes empty matches from a failed read', async () => {
    // A read failure must not be presented as an empty retained history.
    vi.mocked(getAuditLog)
      .mockRejectedValueOnce(new Error('Audit history unavailable'))
      .mockResolvedValueOnce({ ...snapshot, items: [], total: 0 })
    wrapper = mount(AuditLogPanel)
    await flushPromises()
    expect(wrapper.find('[role="alert"]').text()).toContain('unavailable')
    expect(wrapper.text()).not.toContain('No audit entries found')
    await wrapper
      .findAll('button')
      .find((button) => button.text() === 'Retry audit log')!
      .trigger('click')
    await flushPromises()
    expect(wrapper.find('[role="alert"]').exists()).toBe(false)
    expect(wrapper.text()).toContain('No audit entries found')
  })
  it('cancels a pending read and disables overlapping paging when the tab is closed', async () => {
    // Requests belong to the mounted settings section and cannot revive it after navigation.
    vi.mocked(getAuditLog).mockReturnValue(new Promise(() => {}))
    wrapper = mount(AuditLogPanel)
    await nextTick()
    expect(wrapper.find('[role="status"]').text()).toContain('Loading audit history')
    expect(
      wrapper
        .findAll('button')
        .find((button) => button.text() === 'Refresh log')!
        .attributes('disabled'),
    ).toBeDefined()
    const signal = vi.mocked(getAuditLog).mock.calls[0][1]!
    wrapper.unmount()
    wrapper = undefined
    expect(signal.aborted).toBe(true)
  })
  it('returns to page one when a profile change removes the last matching page', async () => {
    // Current profile labels can change while retained receipts remain, shrinking a filtered result.
    vi.mocked(getAuditLog)
      .mockResolvedValueOnce(snapshot)
      .mockResolvedValueOnce({ ...snapshot, offset: 100, total: 2, items: [] })
      .mockResolvedValueOnce({ ...snapshot, offset: 0, total: 2 })
    wrapper = mount(AuditLogPanel)
    await flushPromises()
    await wrapper
      .findAll('button')
      .find((button) => button.text() === 'Next')!
      .trigger('click')
    await flushPromises()
    expect(getAuditLog).toHaveBeenLastCalledWith({ offset: 0, limit: 100 }, expect.any(AbortSignal))
    expect(wrapper.findAll('tbody tr')).toHaveLength(2)
  })
})

it('shows an external application as its own actor kind and identity', async () => {
  // Publication attribution must never render an application as a person or MCP agent.
  vi.mocked(getAuditLog).mockResolvedValue({
    items: [
      {
        ...person,
        actor_kind: 'application',
        user_id: null,
        username: null,
        email: null,
        agent_id: null,
        agent_name: null,
        application_id: 8,
        application_name: 'Portfolio pipeline',
      },
    ],
    total: 1,
    offset: 0,
    limit: 100,
  })
  wrapper = mount(AuditLogPanel)
  await flushPromises()
  expect(wrapper.text()).toContain('External application')
  expect(wrapper.text()).toContain('Portfolio pipeline')
  expect(wrapper.text()).toContain('Application ID: 8')
  expect(wrapper.text()).not.toContain('User ID: 8')
})
