import { flushPromises, mount } from '@vue/test-utils'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import {
  listLogicalDataModels,
  listLogicalEntities,
  deleteLogicalDataModel,
} from '../../services/logicalDataModels'
import { ApiError } from '../../services/auth'
import { actionDecision, resolveActionDecision } from '../../composables/useActionConfirmation'
import type { LogicalDataModelBrowsePage } from '../../services/generated/logical_data_model_browse_page'
import type { LogicalEntityBrowsePage } from '../../services/generated/logical_entity_browse_page'
import LogicalDataModelsOverview from './LogicalDataModelsOverview.vue'
import { getLogicalImportOptions } from '../../services/logicalModelImport'
import { listDomains } from '../../services/domains'
import { chooseDomainOptions, chooseSelectOption, flushAsyncViews } from '../../testUtils'

vi.mock('../../services/domains', () => ({ listDomains: vi.fn() }))

vi.mock('../../services/logicalModelImport', () => ({ getLogicalImportOptions: vi.fn() }))
import LogicalEntitiesOverview from './LogicalEntitiesOverview.vue'

vi.mock('../../services/logicalDataModels', () => ({
  listLogicalDataModels: vi.fn(),
  listLogicalEntities: vi.fn(),
  deleteLogicalDataModel: vi.fn(),
}))

const modelPage = (
  items: LogicalDataModelBrowsePage['items'] = [
    {
      id: 7,
      name: 'Customer & Party',
      code: 'CUSTOMER_PARTY',
      description: 'People and organisations',
      version: '1.0',
      status: 'published',
      data_domain: null,
      entity_count: 10,
      attribute_count: 72,
    },
  ],
  total = items.length,
): LogicalDataModelBrowsePage => ({
  items,
  total,
  offset: 0,
  limit: 25,
  summary: { model_count: total, entity_count: 36, attribute_count: 248 },
  filters: {
    domains: [{ value: 'unassigned', label: 'Unassigned', count: total }],
    statuses: ['published'],
  },
})

const entityPage = (
  items: LogicalEntityBrowsePage['items'] = [
    {
      id: 11,
      logical_data_model_id: 7,
      name: 'Customer',
      code: 'CUSTOMER',
      definition: 'A person or organisation receiving a product.',
      status: 'published',
      ordinal: 0,
      attribute_count: 12,
      primary_identifier_attribute_count: 1,
      foreign_identifier_attribute_count: 2,
    },
  ],
  total = items.length,
): LogicalEntityBrowsePage => ({
  model: {
    id: 7,
    name: 'Customer & Party',
    code: 'CUSTOMER_PARTY',
    status: 'published',
    entity_count: 10,
    attribute_count: 72,
  },
  items,
  total,
  offset: 0,
  limit: 25,
})

beforeEach(() => {
  vi.clearAllMocks()
  vi.mocked(listDomains).mockResolvedValue([])
  resolveActionDecision(false)
  vi.mocked(deleteLogicalDataModel).mockResolvedValue(undefined)
  vi.mocked(getLogicalImportOptions).mockResolvedValue({
    can_import: false,
    domains: [],
    application_domains: [],
    models: [],
  })
  vi.useRealTimers()
  window.history.replaceState(null, '', '/#logical-data-models')
  sessionStorage.clear()
  vi.mocked(listLogicalDataModels).mockResolvedValue(modelPage())
  vi.mocked(listLogicalEntities).mockResolvedValue(entityPage())
})

afterEach(() => {
  resolveActionDecision(false)
  vi.useRealTimers()
  sessionStorage.clear()
})

describe('LogicalDataModelsOverview', () => {
  it('offers the accessible DBML import menu only when the server permits imports', async () => {
    // The hero exposes supported file formats without granting import authority itself.
    vi.mocked(getLogicalImportOptions).mockResolvedValue({
      can_import: true,
      domains: [{ id: 1, name: 'Customer' }],
      application_domains: [],
      models: [],
    })
    const wrapper = mount(LogicalDataModelsOverview)
    await flushPromises()
    await wrapper.get('[aria-haspopup="menu"]').trigger('click')
    expect(wrapper.get('[role="menuitem"]').attributes('href')).toBe(
      '#logical-data-models/import/dbml',
    )
    expect(wrapper.get('[role="menuitem"]').text()).toContain('DBML')
    wrapper.unmount()
  })

  it('shows complete-set totals, truthful domain assignment and a working entity destination', async () => {
    const wrapper = mount(LogicalDataModelsOverview)
    await flushPromises()

    expect(wrapper.get('#logical-models-title').text()).toBe('Logical data models')
    expect(wrapper.get('.logical-models__summary').text()).toContain('36 entities')
    expect(wrapper.get('.logical-models__summary').text()).toContain('248 attributes')
    expect(wrapper.get('tbody').text()).toContain('Unassigned')
    expect(wrapper.get('.logical-models__model a').attributes('href')).toBe(
      '#logical-data-models/7/entities',
    )
    expect(wrapper.text()).not.toContain('Browse entities')
    expect(wrapper.find('button[aria-label="Delete Customer & Party"]').exists()).toBe(false)
    expect(wrapper.text()).toContain('Models without a Data Domain appear as Unassigned')
    wrapper.unmount()
  })

  const permitDeletion = () =>
    vi.mocked(getLogicalImportOptions).mockResolvedValue({
      can_import: true,
      domains: [{ id: 1, name: 'Customer' }],
      application_domains: [],
      models: [
        {
          id: 7,
          name: 'Customer & Party',
          description: null,
          data_domain_id: 1,
          application_domain_id: null,
          data_domain_name: 'Customer',
          application_domain_name: null,
          can_set_data_domain: true,
          can_set_application_domain: false,
          can_delete: true,
        },
      ],
    })

  it('uses the rightmost trash action and confirms before sending deletion', async () => {
    permitDeletion()
    const wrapper = mount(LogicalDataModelsOverview)
    await flushPromises()
    const remove = wrapper.get('button[aria-label="Delete Customer & Party"]')
    expect(wrapper.get('tbody tr td:last-child button').attributes('aria-label')).toBe(
      'Delete Customer & Party',
    )
    expect(remove.get('use').attributes('href')).toMatch(/#trash$/)
    await remove.trigger('click')
    expect(actionDecision.value?.message).toContain('all its Entities, Attributes, Data Types')
    resolveActionDecision(false)
    await flushPromises()
    expect(deleteLogicalDataModel).not.toHaveBeenCalled()
    await remove.trigger('click')
    vi.mocked(listLogicalDataModels).mockResolvedValue(modelPage([], 0))
    resolveActionDecision(true)
    await flushPromises()
    expect(deleteLogicalDataModel).toHaveBeenCalledExactlyOnceWith(7)
    expect(wrapper.text()).toContain('Deleted Logical Data Model "Customer & Party".')
    expect(wrapper.text()).toContain('No logical data models yet')
    expect(wrapper.get('.logical-models__summary').text()).toContain('0 models')
    wrapper.unmount()
  })

  it('keeps referenced models visible and prevents duplicate in-flight deletions', async () => {
    permitDeletion()
    let reject: ((error: Error) => void) | undefined
    vi.mocked(deleteLogicalDataModel).mockReturnValueOnce(
      new Promise((_, fail) => {
        reject = fail
      }),
    )
    const wrapper = mount(LogicalDataModelsOverview)
    await flushPromises()
    await wrapper.get('button[aria-label="Delete Customer & Party"]').trigger('click')
    resolveActionDecision(true)
    await flushPromises()
    expect(
      wrapper.get('button[aria-label="Deleting Customer & Party"]').attributes('disabled'),
    ).toBeDefined()
    reject?.(new ApiError('This model is still referenced by Business Rules.', 409))
    await flushPromises()
    expect(wrapper.get('[role="alert"]').text()).toContain('still referenced')
    expect(wrapper.get('tbody').text()).toContain('Customer & Party')
    expect(deleteLogicalDataModel).toHaveBeenCalledTimes(1)
    wrapper.unmount()
  })

  it('corrects the last page after deletion and reports unavailable action permissions', async () => {
    permitDeletion()
    vi.mocked(listLogicalDataModels).mockResolvedValue(modelPage(undefined, 26))
    const wrapper = mount(LogicalDataModelsOverview)
    await flushPromises()
    await wrapper.get('[aria-label="Next page"]').trigger('click')
    await flushPromises()
    vi.mocked(listLogicalDataModels).mockResolvedValue(modelPage(undefined, 25))
    await wrapper.get('button[aria-label="Delete Customer & Party"]').trigger('click')
    resolveActionDecision(true)
    await flushPromises()
    expect(listLogicalDataModels).toHaveBeenLastCalledWith(expect.objectContaining({ offset: 0 }))
    wrapper.unmount()
    vi.mocked(getLogicalImportOptions).mockRejectedValue(new Error('Unavailable'))
    const failed = mount(LogicalDataModelsOverview)
    await flushPromises()
    expect(failed.get('[role="alert"]').text()).toContain('actions could not be loaded')
    expect(failed.find('button[aria-label="Delete Customer & Party"]').exists()).toBe(false)
    failed.unmount()
  })

  it('groups model Domains under their ancestors without offering unrelated Domains', async () => {
    // Context-only ancestors do not create selectable scopes without published models of their own.
    const base = { description: '', functional_owner_id: 1, icon: null }
    vi.mocked(listDomains).mockResolvedValue([
      { ...base, id: 1, name: 'Commercial', parent_domain_id: null },
      { ...base, id: 2, name: 'Customer', parent_domain_id: 1 },
      { ...base, id: 3, name: 'Retail', parent_domain_id: 2 },
      { ...base, id: 4, name: 'Unrelated', parent_domain_id: null },
    ])
    const data = modelPage()
    data.filters.domains.push(
      { value: '2', label: 'Customer', count: 1 },
      { value: '3', label: 'Retail', count: 1 },
    )
    vi.mocked(listLogicalDataModels).mockResolvedValue(data)
    const wrapper = mount(LogicalDataModelsOverview, { attachTo: document.body })
    await flushPromises()
    await wrapper
      .get('#logical-models-domain-filter-trigger')
      .trigger('keydown', { key: 'ArrowDown' })
    await flushAsyncViews()
    const panel = document.getElementById('logical-models-domain-filter-panel')!
    expect(panel.textContent).toContain('Commercial')
    expect(panel.textContent).not.toContain('Customer')
    expect(panel.textContent).not.toContain('Unrelated')
    const parent = [...panel.querySelectorAll<HTMLInputElement>('input[type="checkbox"]')].find(
      (input) =>
        [...(input.labels ?? [])].some((label) => label.textContent?.includes('Commercial')),
    )!
    expect(parent.disabled).toBe(true)
    panel.querySelector<HTMLButtonElement>('[aria-label="Expand Commercial"]')!.click()
    await flushPromises()
    expect(panel.textContent).toContain('Customer')
    // Nested search retains both ancestors and sends the same scalar Domain value as before.
    const search = panel.querySelector<HTMLInputElement>('input[type="search"]')!
    search.value = 'Retail'
    search.dispatchEvent(new Event('input', { bubbles: true }))
    await flushPromises()
    expect(panel.textContent).toContain('Commercial')
    expect(panel.textContent).toContain('Customer')
    const retail = [...panel.querySelectorAll<HTMLInputElement>('input[type="checkbox"]')].find(
      (input) => [...(input.labels ?? [])].some((label) => label.textContent?.includes('Retail')),
    )!
    retail.click()
    await flushPromises()
    expect(listLogicalDataModels).toHaveBeenLastCalledWith(
      expect.objectContaining({ domain: '3', offset: 0 }),
    )
    await chooseSelectOption(wrapper, 'logical-models-domain-filter', 'Customer')
    expect(listLogicalDataModels).toHaveBeenLastCalledWith(expect.objectContaining({ domain: '2' }))
    await chooseSelectOption(wrapper, 'logical-models-domain-filter', 'Unassigned')
    expect(listLogicalDataModels).toHaveBeenLastCalledWith(
      expect.objectContaining({ domain: 'unassigned' }),
    )
    await chooseDomainOptions(wrapper, 'logical-models-domain-filter', ['Customer', 'Unassigned'])
    expect(listLogicalDataModels).toHaveBeenLastCalledWith(
      expect.objectContaining({ domain: undefined, domains: ['2', 'unassigned'] }),
    )
    await chooseSelectOption(wrapper, 'logical-models-domain-filter', 'All domains')
    expect(listLogicalDataModels).toHaveBeenLastCalledWith(
      expect.objectContaining({ domain: undefined }),
    )
    wrapper.unmount()
  })

  it('retains flat model choices and retries when Domain grouping cannot load', async () => {
    // A hierarchy failure must not block model browsing or the Unassigned filter.
    vi.mocked(listDomains).mockRejectedValueOnce(new Error('Unavailable'))
    const wrapper = mount(LogicalDataModelsOverview)
    await flushPromises()
    expect(wrapper.text()).toContain('Domain grouping could not be loaded.')
    expect(wrapper.get('tbody').text()).toContain('Customer & Party')
    await chooseSelectOption(wrapper, 'logical-models-domain-filter', 'Unassigned')
    expect(listLogicalDataModels).toHaveBeenLastCalledWith(
      expect.objectContaining({ domain: 'unassigned' }),
    )
    const retry = wrapper
      .findAll('button')
      .find((button) => button.text() === 'Retry domain grouping')!
    await retry.trigger('click')
    await flushPromises()
    expect(wrapper.text()).not.toContain('Domain grouping could not be loaded.')
    wrapper.unmount()
  })

  it('debounces text search and applies Data Domain and published filters on the server', async () => {
    const wrapper = mount(LogicalDataModelsOverview)
    await flushPromises()
    vi.useFakeTimers()

    await wrapper.get('input[type="search"]').setValue('party')
    await vi.advanceTimersByTimeAsync(250)
    await flushPromises()
    expect(vi.mocked(listLogicalDataModels)).toHaveBeenLastCalledWith({
      search: 'party',
      domain: undefined,
      status: undefined,
      offset: 0,
      limit: 25,
    })

    await chooseSelectOption(wrapper, 'logical-models-domain-filter', 'Unassigned')
    await wrapper.get('select').setValue('published')
    await flushPromises()
    expect(vi.mocked(listLogicalDataModels)).toHaveBeenLastCalledWith({
      search: 'party',
      domain: 'unassigned',
      status: 'published',
      offset: 0,
      limit: 25,
    })
    wrapper.unmount()
  })

  it('paginates server results and resets all active filters', async () => {
    vi.mocked(listLogicalDataModels).mockResolvedValue(modelPage(undefined, 30))
    const wrapper = mount(LogicalDataModelsOverview)
    await flushPromises()
    await wrapper.get('[aria-label="Next page"]').trigger('click')
    await flushPromises()
    expect(vi.mocked(listLogicalDataModels)).toHaveBeenLastCalledWith(
      expect.objectContaining({ offset: 25, limit: 25 }),
    )
    expect(wrapper.text()).toContain('Page 2 of 2')

    await chooseSelectOption(wrapper, 'logical-models-domain-filter', 'Unassigned')
    await wrapper.get('select').setValue('published')
    await wrapper.get('.marketplace-filter-panel__heading button').trigger('click')
    await flushPromises()
    expect(vi.mocked(listLogicalDataModels)).toHaveBeenLastCalledWith(
      expect.objectContaining({
        search: undefined,
        domain: undefined,
        status: undefined,
        offset: 0,
      }),
    )
    wrapper.unmount()
  })

  it('preserves search when clearing filters without issuing a stale duplicate request', async () => {
    const wrapper = mount(LogicalDataModelsOverview)
    await flushPromises()
    vi.useFakeTimers()

    await wrapper.get('input[type="search"]').setValue('party')
    await vi.advanceTimersByTimeAsync(250)
    await flushPromises()
    const callsBeforeReset = vi.mocked(listLogicalDataModels).mock.calls.length

    await wrapper.get('.marketplace-filter-panel__heading button').trigger('click')
    await flushPromises()
    expect(vi.mocked(listLogicalDataModels).mock.calls).toHaveLength(callsBeforeReset + 1)
    expect(vi.mocked(listLogicalDataModels)).toHaveBeenLastCalledWith(
      expect.objectContaining({ search: 'party', offset: 0 }),
    )
    wrapper.unmount()
  })

  it('ignores a stale response and presents retry and empty states', async () => {
    let resolveInitial: ((page: LogicalDataModelBrowsePage) => void) | undefined
    const initialRequest = new Promise<LogicalDataModelBrowsePage>((resolve) => {
      resolveInitial = resolve
    })
    vi.mocked(listLogicalDataModels)
      .mockReturnValueOnce(initialRequest)
      .mockResolvedValueOnce(modelPage())
      .mockRejectedValueOnce(new Error('Unavailable'))
      .mockResolvedValueOnce(modelPage([], 0))

    const wrapper = mount(LogicalDataModelsOverview)
    vi.useFakeTimers()
    await wrapper.get('input[type="search"]').setValue('customer')
    await vi.advanceTimersByTimeAsync(250)
    await flushPromises()
    resolveInitial?.(modelPage([{ ...modelPage().items[0], id: 99, name: 'Stale model' }]))
    await flushPromises()
    expect(wrapper.text()).toContain('Customer & Party')
    expect(wrapper.text()).not.toContain('Stale model')
    wrapper.unmount()
    vi.useRealTimers()

    const failed = mount(LogicalDataModelsOverview)
    await flushPromises()
    expect(failed.get('[role="alert"]').text()).toContain('could not be loaded')
    await failed.get('[role="alert"] button').trigger('click')
    await flushPromises()
    expect(failed.get('[role="status"]').text()).toContain(
      'No logical data models match your filters',
    )
    failed.unmount()
  })
})

describe('LogicalEntitiesOverview', () => {
  it('keeps the shared search field labelled and applies debounced entity search', async () => {
    window.history.replaceState(null, '', '/#logical-data-models/3/entities')
    const wrapper = mount(LogicalEntitiesOverview, { props: { modelId: 3 } })
    await flushPromises()
    vi.useFakeTimers()

    expect(wrapper.get('.domain-search--compact').attributes('role')).toBe('search')
    expect(wrapper.get('label[for="logical-entities-search"]').text()).toBe('Search entities')
    await wrapper.get('#logical-entities-search').setValue('  customer  ')
    await vi.advanceTimersByTimeAsync(250)
    await flushPromises()
    expect(vi.mocked(listLogicalEntities)).toHaveBeenLastCalledWith(
      3,
      expect.objectContaining({ search: 'customer', offset: 0, limit: 25 }),
      expect.any(AbortSignal),
    )

    await wrapper.get('.logical-entities__reset').trigger('click')
    await flushPromises()
    expect(wrapper.get<HTMLInputElement>('#logical-entities-search').element.value).toBe('')
    expect(vi.mocked(listLogicalEntities)).toHaveBeenLastCalledWith(
      3,
      expect.objectContaining({ search: undefined, offset: 0, limit: 25 }),
      expect.any(AbortSignal),
    )
    wrapper.unmount()
  })

  it('uses the parent model context and links published entities to their details', async () => {
    window.history.replaceState(null, '', '/#logical-data-models/7/entities')
    const wrapper = mount(LogicalEntitiesOverview, { props: { modelId: 7 } })
    await flushPromises()

    expect(wrapper.get('#logical-entities-title').text()).toBe('Customer & Party')
    expect(wrapper.get('.app-breadcrumb').text()).toContain('Customer & Party')
    expect(wrapper.get('tbody').text()).toContain('Customer')
    expect(wrapper.get('tbody').text()).toContain('12')
    expect(wrapper.get('tbody a').attributes('href')).toBe('#logical-data-models/7/entities/11')
    expect(vi.mocked(listLogicalEntities)).toHaveBeenCalledWith(
      7,
      expect.objectContaining({ offset: 0, limit: 25 }),
      expect.any(AbortSignal),
    )
    wrapper.unmount()
  })
})
