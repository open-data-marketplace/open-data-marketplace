import { flushPromises, mount } from '@vue/test-utils'
import { afterEach, beforeEach, expect, it, vi } from 'vitest'
import AuditExplorerPanel from './AuditExplorerPanel.vue'
import AppSelect from '../shared/AppSelect.vue'
import { nextTick } from 'vue'
import {
  exportAudit,
  getAuditSubjects,
  getAuditDomainOptions,
  searchAudit,
} from '../../services/auditExplorer'
import type { AuditExplorerPage } from '../../services/generated/audit_explorer_page'
import type { AuditExplorerEntry } from '../../services/generated/audit_explorer_entry'
import { chooseSelectOption } from '../../testUtils'

vi.mock('../../services/auditExplorer', () => ({
  searchAudit: vi.fn(),
  getAuditSubjects: vi.fn(),
  getAuditDomainOptions: vi.fn(),
  exportAudit: vi.fn(),
}))
const event: AuditExplorerEntry = {
  id: 1,
  timestamp: '2026-11-03T12:00:00Z',
  actor_kind: 'system',
  actor_id: 'background-worker',
  user_id: null,
  username: null,
  email: null,
  agent_id: null,
  agent_name: null,
  operation: 'update',
  object_type: 'data_product',
  object_id: '8',
  description: 'Updated status',
  actor_label: 'System #background-worker',
  subject_type: 'data_product',
  subject_id: '8',
  subject_label: 'Customer 360',
  source: 'worker',
  outcome: 'success',
  schema_version: 2,
  changes: {
    status: {
      before: { present: true, type: 'string', value: 'proposed' },
      after: { present: true, type: 'string', value: 'approved' },
    },
    password: { value_policy: 'redacted', changed: true },
  },
  subjects: [
    {
      subject_type: 'data_product',
      subject_id: '8',
      relationship: 'primary',
      display_name: 'Customer 360',
    },
  ],
}
const result: AuditExplorerPage = {
  filters: {},
  items: [event],
  statistics: {
    event_count: 26,
    subjects_changed: 1,
    unique_actors: 1,
    latest_event_at: event.timestamp,
  },
  next_cursor: 'next',
  snapshot: 'snapshot',
  date_from: '2026-10-04T00:00:00Z',
  date_to: '2026-11-04T00:00:00Z',
}
let wrapper: ReturnType<typeof mount>
beforeEach(() => {
  // Representative server responses exercise UI behavior without changing real audit evidence.
  vi.mocked(getAuditDomainOptions).mockResolvedValue({ domains: [], applications: [] })
  vi.mocked(searchAudit).mockResolvedValue(result)
  vi.mocked(getAuditSubjects).mockResolvedValue([{ value: 'data_product', label: 'Data Products' }])
  vi.mocked(exportAudit).mockResolvedValue(undefined)
})
afterEach(() => {
  wrapper?.unmount()
  vi.resetAllMocks()
})
function button(name: string) {
  // Actions are located by visible labels so tests follow the administrator journey.
  return wrapper.findAll('button').find((value) => value.text() === name)!
}
it('keeps exact tree Domain criteria, including historical IDs and bounded ancestors', async () => {
  // Suggestions remain bounded; retained history can still be queried with an explicit missing ID.
  vi.mocked(getAuditDomainOptions).mockResolvedValue({
    domains: [
      { id: 10, name: 'International', description: '', functional_owner_id: 1, icon: null },
      {
        id: 11,
        name: 'Belgium',
        parent_domain_id: 10,
        description: '',
        functional_owner_id: 1,
        icon: null,
      },
      {
        id: 12,
        name: 'Other branch',
        parent_domain_id: 999,
        description: '',
        functional_owner_id: 1,
        icon: null,
      },
    ],
    applications: [],
  })
  wrapper = mount(AuditExplorerPanel)
  await flushPromises()
  await chooseSelectOption(wrapper, 'explorer-data-domain', 'Belgium')
  expect(searchAudit).toHaveBeenLastCalledWith(
    expect.objectContaining({ data_domain_id: 11 }),
    undefined,
    expect.any(AbortSignal),
  )
  expect(wrapper.text()).not.toContain('Some domain relationships are invalid')
  const exactId = wrapper
    .findAll('label')
    .find((label) => label.text() === 'Data domain ID')!
    .get('input')
  await exactId.setValue('999')
  await wrapper.find('form').trigger('submit')
  await flushPromises()
  expect(wrapper.get('#explorer-data-domain').text()).toContain('Data domain #999')
  expect(searchAudit).toHaveBeenLastCalledWith(
    expect.objectContaining({ data_domain_id: 999 }),
    undefined,
    expect.any(AbortSignal),
  )
})

it('loads server KPIs, renders table and expands retained before/after and linked subjects', async () => {
  // A row exposes actual structured evidence with explicit redaction.
  let resolveInitial!: (value: AuditExplorerPage) => void
  vi.mocked(searchAudit).mockImplementationOnce(
    () =>
      new Promise((resolve) => {
        resolveInitial = resolve
      }),
  )
  wrapper = mount(AuditExplorerPanel)
  await nextTick()
  expect(wrapper.text()).toContain('Loading audit events')
  resolveInitial(result)
  await flushPromises()
  expect(wrapper.text()).toContain('26 matching events')
  expect(wrapper.text()).toContain('Customer 360')
  expect(wrapper.findAll('tbody tr')).toHaveLength(1)
  await button('View changes').trigger('click')
  expect(wrapper.text()).toContain('Before: proposed')
  expect(wrapper.text()).toContain('After: approved')
  expect(wrapper.text()).toContain('values redacted')
  expect(button('Hide changes').attributes('aria-expanded')).toBe('true')
  await wrapper.find('.subject-chip').trigger('click')
  await flushPromises()
  expect(searchAudit).toHaveBeenLastCalledWith(
    expect.objectContaining({ subject_type: 'data_product', subject_id: '8' }),
    undefined,
    expect.any(AbortSignal),
  )
})
it('submits search on Enter and preserves filters, resets cursor and clears controls', async () => {
  // Text changes are drafts until submission; filter changes reset the active page.
  wrapper = mount(AuditExplorerPanel)
  await flushPromises()
  await button('Next').trigger('click')
  await flushPromises()
  expect(searchAudit).toHaveBeenLastCalledWith(expect.any(Object), 'next', expect.any(AbortSignal))
  await wrapper.find('#explorer-search').setValue('Customer')
  await wrapper.find('form').trigger('submit')
  await flushPromises()
  expect(searchAudit).toHaveBeenLastCalledWith(
    expect.objectContaining({ q: 'Customer', outcome: 'success' }),
    undefined,
    expect.any(AbortSignal),
  )
  wrapper.findAllComponents(AppSelect)[0].vm.$emit('update:modelValue', 'data_product')
  await flushPromises()
  expect(searchAudit).toHaveBeenLastCalledWith(
    expect.objectContaining({ subject_type: 'data_product', q: 'Customer' }),
    undefined,
    expect.any(AbortSignal),
  )
  await button('Clear filters').trigger('click')
  await flushPromises()
  expect(searchAudit).toHaveBeenLastCalledWith(
    expect.objectContaining({ q: '' }),
    undefined,
    expect.any(AbortSignal),
  )
  expect(vi.mocked(searchAudit).mock.lastCall?.[0].subject_type).toBeUndefined()
})
it('shares results and expansion across timeline/table, then exports submitted filters', async () => {
  // Switching presentation does not trigger another search or alter its snapshot.
  wrapper = mount(AuditExplorerPanel)
  await flushPromises()
  await button('Timeline').trigger('click')
  expect(wrapper.find('.audit-timeline').exists()).toBe(true)
  await button('View changes').trigger('click')
  expect(wrapper.find('.audit-change-details').exists()).toBe(true)
  await button('Table').trigger('click')
  expect(wrapper.find('.audit-table').exists()).toBe(true)
  expect(searchAudit).toHaveBeenCalledTimes(1)
  await button('Export results').trigger('click')
  await flushPromises()
  expect(exportAudit).toHaveBeenCalledWith(
    expect.objectContaining({ outcome: 'success' }),
    'snapshot',
    'csv',
  )
})
it('handles empty, legacy, API failure, recovery and export errors without invented zeros', async () => {
  // Incomplete history stays readable and failure never looks like an empty catalogue.
  vi.mocked(searchAudit).mockResolvedValueOnce({
    ...result,
    items: [
      {
        ...event,
        changes: null,
        subjects: [],
        source: null,
        subject_label: null,
        schema_version: 1,
      },
    ],
  })
  wrapper = mount(AuditExplorerPanel)
  await flushPromises()
  await button('View changes').trigger('click')
  expect(wrapper.text()).toContain('Structured differences were not recorded')
  vi.mocked(exportAudit).mockRejectedValueOnce(new Error('Export exceeds 5,000'))
  await button('Export results').trigger('click')
  await flushPromises()
  expect(wrapper.text()).toContain('Export exceeds 5,000')
  vi.mocked(searchAudit).mockRejectedValueOnce(new Error('Unavailable'))
  await button('Search').trigger('click')
  await flushPromises()
  expect(wrapper.text()).toContain('Unavailable')
  expect(wrapper.text()).not.toContain('0 matching events')
  vi.mocked(searchAudit).mockResolvedValueOnce({
    ...result,
    items: [],
    next_cursor: null,
    statistics: { ...result.statistics, event_count: 0 },
  })
  await button('Retry search').trigger('click')
  await flushPromises()
  expect(wrapper.text()).toContain('No audit events match')
})
it('ignores superseded responses and aborts stale search requests', async () => {
  // Rapid filter changes cannot let a slower request overwrite the latest investigation.
  let resolveOld!: (value: AuditExplorerPage) => void
  vi.mocked(searchAudit).mockImplementationOnce(
    () =>
      new Promise((resolve) => {
        resolveOld = resolve
      }),
  )
  wrapper = mount(AuditExplorerPanel)
  await flushPromises()
  const oldSignal = vi.mocked(searchAudit).mock.calls[0][2]
  await button('Search').trigger('click')
  await flushPromises()
  expect(oldSignal?.aborted).toBe(true)
  resolveOld({ ...result, statistics: { ...result.statistics, event_count: 999 } })
  await flushPromises()
  expect(wrapper.text()).toContain('26 matching events')
  expect(wrapper.text()).not.toContain('999 matching events')
})
