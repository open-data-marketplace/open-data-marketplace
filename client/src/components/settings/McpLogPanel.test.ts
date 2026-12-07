import { flushPromises, mount } from '@vue/test-utils'
import { nextTick } from 'vue'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import McpLogPanel from './McpLogPanel.vue'
import AppSelect from '../shared/AppSelect.vue'
import { getMcpLog } from '../../services/mcpLog'
import type { McpLogEntry } from '../../services/generated/mcp_log_entry'
import type { McpLogPage } from '../../services/generated/mcp_log_page'

vi.mock('../../services/mcpLog', () => ({ getMcpLog: vi.fn() }))
const person: McpLogEntry = {
  id: 12,
  timestamp: '2026-10-22T10:30:00Z',
  caller_kind: 'user',
  username: 'alex',
  email: 'alex@example.test',
  agent_id: null,
  agent_name: null,
  domain_id: null,
  tool_name: 'search_marketplace',
  action: null,
  correlation_id: 'call-12',
  outcome: 'succeeded',
  status_code: 200,
  duration_ms: 35,
}
const agent: McpLogEntry = {
  ...person,
  id: 11,
  caller_kind: 'agent',
  username: null,
  email: null,
  agent_id: 42,
  agent_name: 'Catalogue assistant',
  outcome: 'denied',
  status_code: 403,
}
const snapshot: McpLogPage = { items: [person, agent], total: 205, offset: 0, limit: 100 }
let wrapper: ReturnType<typeof mount> | undefined
beforeEach(() => {
  // Retain representative human and independent-agent identities in each view fixture.
  vi.mocked(getMcpLog).mockResolvedValue(snapshot)
})
afterEach(() => {
  wrapper?.unmount()
  vi.resetAllMocks()
})
describe('MCP log settings', () => {
  it('loads a bounded first page and displays identity, timestamp, tool and execution details', async () => {
    // The view renders server ordering rather than loading all receipts for client sorting.
    wrapper = mount(McpLogPanel)
    await flushPromises()
    expect(getMcpLog).toHaveBeenCalledWith({ offset: 0, limit: 100 }, expect.any(AbortSignal))
    expect(wrapper.findAll('tbody tr')).toHaveLength(2)
    expect(wrapper.text()).toContain('alex@example.test')
    expect(wrapper.text()).toContain('Catalogue assistant')
    expect(wrapper.text()).toContain('Agent ID: 42')
    expect(wrapper.find('time').attributes('datetime')).toBe(person.timestamp)
    expect(wrapper.find('th[aria-sort="descending"]').text()).toContain('Timestamp')
    expect(wrapper.find('details').text()).toContain('call-12')
  })
  it('applies outcome, tool and caller search on the server, preserves filters across pages and resets offset', async () => {
    // Submitted criteria stay consistent across pages; applying new criteria returns to newest matches.
    wrapper = mount(McpLogPanel)
    await flushPromises()
    await wrapper.find('button[aria-controls="mcp-log-filters"]').trigger('click')
    wrapper.findAllComponents(AppSelect)[0].vm.$emit('update:modelValue', 'denied')
    wrapper.findAllComponents(AppSelect)[1].vm.$emit('update:modelValue', 'agent')
    await wrapper.find('#mcp-search').setValue('  harvester@example.test  ')
    await wrapper.find('#mcp-tool-search').setValue('  search_marketplace  ')
    await wrapper.find('form').trigger('submit')
    await flushPromises()
    expect(getMcpLog).toHaveBeenLastCalledWith(
      {
        offset: 0,
        limit: 100,
        outcome: 'denied',
        caller_kind: 'agent',
        actor_search: 'harvester@example.test',
        tool_search: 'search_marketplace',
      },
      expect.any(AbortSignal),
    )
    vi.mocked(getMcpLog).mockResolvedValue({ ...snapshot, offset: 100 })
    await wrapper
      .findAll('button')
      .find((button) => button.text() === 'Next')!
      .trigger('click')
    await flushPromises()
    expect(getMcpLog).toHaveBeenLastCalledWith(
      {
        offset: 100,
        limit: 100,
        outcome: 'denied',
        caller_kind: 'agent',
        actor_search: 'harvester@example.test',
        tool_search: 'search_marketplace',
      },
      expect.any(AbortSignal),
    )
    await wrapper
      .findAll('button')
      .find((button) => button.text() === 'Reset')!
      .trigger('click')
    await flushPromises()
    expect(getMcpLog).toHaveBeenLastCalledWith(
      {
        offset: 0,
        limit: 100,
        outcome: undefined,
        caller_kind: undefined,
        actor_search: '',
        tool_search: '',
      },
      expect.any(AbortSignal),
    )
  })
  it('retains deleted actor IDs and escapes untrusted profile labels', async () => {
    // Missing profiles do not erase retained attribution or become executable markup.
    vi.mocked(getMcpLog).mockResolvedValue({
      ...snapshot,
      items: [
        { ...person, username: null, email: null },
        { ...agent, agent_name: null },
        { ...agent, id: 10, agent_name: '<img src=x onerror=alert(1)>' },
      ],
    })
    wrapper = mount(McpLogPanel)
    await flushPromises()
    expect(wrapper.text()).toContain('Unknown user')
    expect(wrapper.text()).toContain('Agent #42')
    expect(wrapper.text()).toContain('<img src=x onerror=alert(1)>')
    expect(wrapper.find('img').exists()).toBe(false)
  })
  it('offers retry on failures and distinguishes empty matches from a failed read', async () => {
    // A read failure must not be presented as an empty retained history.
    vi.mocked(getMcpLog)
      .mockRejectedValueOnce(new Error('MCP history unavailable'))
      .mockResolvedValueOnce({ ...snapshot, items: [], total: 0 })
    wrapper = mount(McpLogPanel)
    await flushPromises()
    expect(wrapper.find('[role="alert"]').text()).toContain('unavailable')
    expect(wrapper.text()).not.toContain('No MCP entries found')
    await wrapper
      .findAll('button')
      .find((button) => button.text() === 'Retry MCP log')!
      .trigger('click')
    await flushPromises()
    expect(wrapper.find('[role="alert"]').exists()).toBe(false)
    expect(wrapper.text()).toContain('No MCP entries found')
  })
  it('cancels a pending read and disables overlapping paging when the tab is closed', async () => {
    // Requests belong to the mounted settings section and cannot revive it after navigation.
    vi.mocked(getMcpLog).mockReturnValue(new Promise(() => {}))
    wrapper = mount(McpLogPanel)
    await nextTick()
    expect(wrapper.find('[role="status"]').text()).toContain('Loading MCP history')
    expect(
      wrapper
        .findAll('button')
        .find((button) => button.text() === 'Refresh log')!
        .attributes('disabled'),
    ).toBeDefined()
    const signal = vi.mocked(getMcpLog).mock.calls[0][1]!
    wrapper.unmount()
    wrapper = undefined
    expect(signal.aborted).toBe(true)
  })
  it('returns to page one when retention removes the last matching page', async () => {
    // Retention may shrink the matching history while an administrator browses later pages.
    vi.mocked(getMcpLog)
      .mockResolvedValueOnce(snapshot)
      .mockResolvedValueOnce({ ...snapshot, offset: 100, total: 2, items: [] })
      .mockResolvedValueOnce({ ...snapshot, offset: 0, total: 2 })
    wrapper = mount(McpLogPanel)
    await flushPromises()
    await wrapper
      .findAll('button')
      .find((button) => button.text() === 'Next')!
      .trigger('click')
    await flushPromises()
    expect(getMcpLog).toHaveBeenLastCalledWith({ offset: 0, limit: 100 }, expect.any(AbortSignal))
    expect(wrapper.findAll('tbody tr')).toHaveLength(2)
  })
})
