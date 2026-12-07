import { confirmAction } from '../../composables/useActionConfirmation'
import { flushPromises, mount } from '@vue/test-utils'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import AttributeDefinitionsAdminPage from './AttributeDefinitionsAdminPage.vue'
import AttributeDefinitionForm from './AttributeDefinitionForm.vue'
import { chooseSelectOption } from '../../testUtils'
import type { AttributeDefinition, AttributeDataType } from '../../services/assetAttributeTypes'

const timestamps = { created_at: '2026-01-01T00:00:00', updated_at: '2026-01-01T00:00:00' }
const assetTypes = [
  {
    ...timestamps,
    id: 1,
    name: 'Table',
    code: 'table',
    description: null,
    icon: null,
    is_active: true,
    is_system_default: true,
    sort_order: 1,
    asset_count: 0,
  },
  {
    ...timestamps,
    id: 2,
    name: 'View',
    code: 'view',
    description: null,
    icon: null,
    is_active: true,
    is_system_default: true,
    sort_order: 2,
    asset_count: 0,
  },
]
const dataTypes: AttributeDataType[] = [
  'string',
  'text',
  'integer',
  'decimal',
  'boolean',
  'date',
  'datetime',
  'json',
]
const base: AttributeDefinition = {
  ...timestamps,
  id: 1,
  asset_type_id: 1,
  asset_type: { id: 1, name: 'Table', code: 'table', icon: null },
  name: 'Row Count',
  code: 'row_count',
  description: 'Number of rows in the table.',
  data_type: 'integer',
  is_active: true,
  is_required: false,
  is_multi_value: false,
  default_value: null,
  sort_order: 0,
  has_values: false,
}
const viewDefinition: AttributeDefinition = {
  ...base,
  id: 2,
  asset_type_id: 2,
  asset_type: { id: 2, name: 'View', code: 'view', icon: null },
  is_active: false,
  is_required: true,
  default_value: 0,
}
const json = (body: unknown, status = 200) =>
  new Response(JSON.stringify(body), { status, headers: { 'Content-Type': 'application/json' } })
function stubApi(
  initial = [base, viewDefinition],
  options: {
    listError?: boolean
    optionsError?: boolean
    saveError?: string
    emptyTypes?: boolean
  } = {},
) {
  const records = initial.map((item) => ({ ...item }))
  const fetchMock = vi.fn(async (input: string, init?: RequestInit) => {
    const url = new URL(input, 'http://localhost')
    if (url.pathname === '/api/asset-types')
      return json({
        items: options.emptyTypes ? [] : assetTypes,
        total: options.emptyTypes ? 0 : assetTypes.length,
      })
    if (url.pathname === '/api/asset-attribute-types/options') {
      return options.optionsError
        ? json({ detail: 'Options unavailable' }, 503)
        : json({ data_types: dataTypes })
    }
    if (url.pathname === '/api/asset-attribute-types' && init?.method === 'GET') {
      if (options.listError) return json({ detail: 'Service unavailable' }, 503)
      const search = url.searchParams.get('search')?.toLowerCase() ?? ''
      const active = url.searchParams.get('active')
      const dataType = url.searchParams.get('data_type')
      const assetType = url.searchParams.get('asset_type_id')
      const matches = records.filter(
        (item) =>
          `${item.name} ${item.code} ${item.description}`.toLowerCase().includes(search) &&
          (active === null || item.is_active === (active === 'true')) &&
          (dataType === null || item.data_type === dataType) &&
          (assetType === null || item.asset_type_id === Number(assetType)),
      )
      const offset = Number(url.searchParams.get('offset') ?? 0)
      const limit = Number(url.searchParams.get('limit') ?? 12)
      return json({ items: matches.slice(offset, offset + limit), total: matches.length })
    }
    if (options.saveError) return json({ detail: options.saveError }, 409)
    if (init?.method === 'POST') {
      const ownerId = Number(url.pathname.split('/')[3])
      const owner = assetTypes.find((type) => type.id === ownerId)!
      const created = {
        ...base,
        ...JSON.parse(String(init.body)),
        id: records.length + 3,
        asset_type_id: ownerId,
        asset_type: owner,
      }
      records.push(created)
      return json(created, 201)
    }
    const record = records.find((item) => item.id === Number(url.pathname.split('/').pop()))
    if (record && init?.method === 'PATCH') {
      Object.assign(record, JSON.parse(String(init.body)))
      return json(record)
    }
    if (record && init?.method === 'DELETE') {
      record.is_active = false
      return json(record)
    }
    return json({ detail: 'Unexpected request' }, 404)
  })
  vi.stubGlobal('fetch', fetchMock)
  return fetchMock
}
function findButton(wrapper: ReturnType<typeof mount>, label: string) {
  const button = wrapper.findAll('button').find((item) => item.text() === label)
  if (!button) throw new Error(`Button not found: ${label}`)
  return button
}
beforeEach(() => {
  Object.defineProperty(HTMLElement.prototype, 'showPopover', {
    configurable: true,
    value: vi.fn(),
  })
  Object.defineProperty(HTMLElement.prototype, 'hidePopover', {
    configurable: true,
    value: vi.fn(),
  })
})
afterEach(() => {
  vi.useRealTimers()
  vi.unstubAllGlobals()
  vi.restoreAllMocks()
  Reflect.deleteProperty(HTMLElement.prototype, 'showPopover')
  Reflect.deleteProperty(HTMLElement.prototype, 'hidePopover')
  document.body.innerHTML = ''
})

describe('AttributeDefinitionsAdminPage', () => {
  it('shows independent definitions for each owning Asset Type, not fictitious assignment counts', async () => {
    stubApi()
    const wrapper = mount(AttributeDefinitionsAdminPage)
    await flushPromises()
    expect(wrapper.findAll('tbody tr')).toHaveLength(2)
    expect(wrapper.get('tbody').text()).toContain('Table')
    expect(wrapper.get('tbody').text()).toContain('View')
    expect(wrapper.get('tbody').text()).toContain('Required')
    expect(wrapper.get('tbody').text()).toContain('Optional')
    expect(wrapper.get('tbody').text()).toContain('Inactive')
    expect(wrapper.text()).toContain('Showing 1–2 of 2 attribute definitions')
    expect(wrapper.text()).not.toContain('System default')
    wrapper.unmount()
  })

  it('views the real assignment and its own required and default settings', async () => {
    stubApi()
    const wrapper = mount(AttributeDefinitionsAdminPage)
    await flushPromises()
    await wrapper.get('[aria-label="View assignments for Row Count (View)"]').trigger('click')
    expect(wrapper.find('form.attribute-definition-form').exists()).toBe(false)
    const detail = wrapper.get('.attribute-assignments')
    expect(detail.text()).toContain('Each definition belongs to one Asset Type')
    expect(detail.get('tbody').text()).toContain('View')
    expect(detail.get('tbody').text()).toContain('Required')
    expect(detail.get('.attribute-default-preview').text()).toBe('0')
    await findButton(wrapper, 'Close assignments').trigger('click')
    expect(wrapper.find('.attribute-assignments').exists()).toBe(false)
    wrapper.unmount()
  })

  it('searches and combines backend data type, owner and status filters', async () => {
    const fetchMock = stubApi()
    vi.useFakeTimers()
    const wrapper = mount(AttributeDefinitionsAdminPage, { attachTo: document.body })
    await flushPromises()
    await wrapper.get('#attributes-search').setValue('row_count')
    await vi.advanceTimersByTimeAsync(300)
    await flushPromises()
    await chooseSelectOption(wrapper, 'data-type-filter', 'Integer')
    await chooseSelectOption(wrapper, 'asset-type-filter', 'View')
    await chooseSelectOption(wrapper, 'status-filter', 'Inactive')
    const calls = fetchMock.mock.calls.filter(([url]) =>
      url.startsWith('/api/asset-attribute-types?'),
    )
    const params = new URL(calls[calls.length - 1][0], 'http://localhost').searchParams
    expect(Object.fromEntries(params)).toMatchObject({
      search: 'row_count',
      data_type: 'integer',
      asset_type_id: '2',
      active: 'false',
      offset: '0',
      limit: '12',
    })
    expect(wrapper.findAll('tbody tr')).toHaveLength(1)
    await wrapper.get('.metadata-clear').trigger('click')
    await vi.advanceTimersByTimeAsync(300)
    await flushPromises()
    expect(wrapper.findAll('tbody tr')).toHaveLength(2)
    wrapper.unmount()
  })

  it('paginates using server counts and resets the page on filtering', async () => {
    const fetchMock = stubApi(
      Array.from({ length: 13 }, (_, id) => ({ ...base, id: id + 1, name: `Attribute ${id + 1}` })),
    )
    const wrapper = mount(AttributeDefinitionsAdminPage, { attachTo: document.body })
    await flushPromises()
    expect(wrapper.findAll('tbody tr')).toHaveLength(12)
    await wrapper.get('[aria-label="Page 2"]').trigger('click')
    await flushPromises()
    expect(wrapper.text()).toContain('Showing 13–13 of 13 attribute definitions')
    await chooseSelectOption(wrapper, 'status-filter', 'Active')
    const calls = fetchMock.mock.calls.filter(([url]) =>
      url.startsWith('/api/asset-attribute-types?'),
    )
    expect(calls[calls.length - 1][0]).toContain('offset=0')
    wrapper.unmount()
  })

  it('creates a definition for the selected Asset Type with no invented default', async () => {
    const fetchMock = stubApi([])
    const wrapper = mount(AttributeDefinitionsAdminPage, { attachTo: document.body })
    await flushPromises()
    expect(wrapper.text()).toContain('No attribute definitions')
    await wrapper.get('.metadata-management__header .create-button').trigger('click')
    await wrapper.get('#attribute-name').setValue('Nullable')
    await wrapper.get('#attribute-code').setValue('nullable')
    await chooseSelectOption(wrapper, 'attribute-data-type', 'Boolean')
    await chooseSelectOption(wrapper, 'attribute-asset-type', 'View')
    await wrapper.get('#attribute-required').setValue(true)
    await wrapper.get('form.attribute-definition-form').trigger('submit')
    await flushPromises()
    const post = fetchMock.mock.calls.find(([, init]) => init?.method === 'POST')!
    expect(post[0]).toBe('/api/asset-types/2/attribute-types')
    expect(JSON.parse(String(post[1]?.body))).toMatchObject({
      name: 'Nullable',
      code: 'nullable',
      data_type: 'boolean',
      default_value: null,
      is_required: true,
    })
    expect(wrapper.get('tbody').text()).toContain('Nullable')
    expect(wrapper.get('tbody').text()).toContain('View')
    wrapper.unmount()
  })

  it('keeps code/owner stable and freezes only used data type/multiplicity', async () => {
    const fetchMock = stubApi([{ ...base, has_values: true, default_value: 0 }])
    const wrapper = mount(AttributeDefinitionsAdminPage)
    await flushPromises()
    await wrapper.get('[aria-label="Edit Row Count (Table)"]').trigger('click')
    for (const selector of [
      '#attribute-code',
      '#attribute-asset-type',
      '#attribute-data-type',
      '#attribute-multi-value',
    ]) {
      expect(wrapper.get(selector).attributes('disabled')).toBeDefined()
    }
    expect(wrapper.get('#attribute-required').attributes('disabled')).toBeUndefined()
    expect(wrapper.get('#attribute-active').attributes('disabled')).toBeUndefined()
    await wrapper.get('#attribute-name').setValue('Rows')
    await wrapper.get('#attribute-use-default').setValue(false)
    await wrapper.get('form.attribute-definition-form').trigger('submit')
    await flushPromises()
    const patch = fetchMock.mock.calls.find(([, init]) => init?.method === 'PATCH')!
    const payload = JSON.parse(String(patch[1]?.body))
    expect(payload.default_value).toBeNull()
    expect(payload).not.toHaveProperty('code')
    expect(payload).not.toHaveProperty('asset_type_id')
    expect(payload.data_type).toBe('integer')
    wrapper.unmount()
  })

  it('allows editing unused data types and surfaces protected edits without losing input', async () => {
    stubApi([base], { saveError: 'Data type and multi-value cannot change while values exist' })
    const wrapper = mount(AttributeDefinitionsAdminPage, { attachTo: document.body })
    await flushPromises()
    await wrapper.get('[aria-label="Edit Row Count (Table)"]').trigger('click')
    await chooseSelectOption(wrapper, 'attribute-data-type', 'Decimal')
    await wrapper.get('form.attribute-definition-form').trigger('submit')
    await flushPromises()
    expect(wrapper.get('[role="alert"]').text()).toContain('cannot change while values exist')
    expect(wrapper.get('#attribute-data-type').text()).toContain('Decimal')
    wrapper.unmount()
  })

  it('shows duplicate-code backend errors and preserves the selected owner', async () => {
    stubApi([], { saveError: 'Attribute code already exists for this asset type' })
    const wrapper = mount(AttributeDefinitionsAdminPage, { attachTo: document.body })
    await flushPromises()
    await wrapper.get('.metadata-management__header .create-button').trigger('click')
    await wrapper.get('#attribute-name').setValue('Rows')
    await wrapper.get('#attribute-code').setValue('row_count')
    await chooseSelectOption(wrapper, 'attribute-data-type', 'Integer')
    await chooseSelectOption(wrapper, 'attribute-asset-type', 'Table')
    await wrapper.get('form.attribute-definition-form').trigger('submit')
    await flushPromises()
    expect(wrapper.get('[role="alert"]').text()).toContain('already exists for this asset type')
    expect(wrapper.get('#attribute-asset-type').text()).toContain('Table')
    wrapper.unmount()
  })

  it('confirms deactivation and allows reactivation without deleting records', async () => {
    const fetchMock = stubApi([base])
    const confirm = vi.mocked(confirmAction).mockResolvedValue(false)
    const wrapper = mount(AttributeDefinitionsAdminPage)
    await flushPromises()
    await wrapper.get('[aria-label="Deactivate Row Count (Table)"]').trigger('click')
    expect(fetchMock.mock.calls.some(([, init]) => init?.method === 'DELETE')).toBe(false)
    confirm.mockResolvedValue(true)
    await wrapper.get('[aria-label="Deactivate Row Count (Table)"]').trigger('click')
    await flushPromises()
    expect(wrapper.get('tbody').text()).toContain('Inactive')
    expect(confirm).toHaveBeenCalledWith(
      expect.stringContaining('Stored Asset values are kept'),
      'Deactivate attribute',
    )
    await wrapper.get('[aria-label="Activate Row Count (Table)"]').trigger('click')
    await flushPromises()
    expect(
      fetchMock.mock.calls.some(
        ([, init]) => init?.method === 'PATCH' && JSON.parse(String(init.body)).is_active === true,
      ),
    ).toBe(true)
    expect(wrapper.findAll('tbody tr')).toHaveLength(1)
    wrapper.unmount()
  })

  it('shows empty search results and clears filters', async () => {
    stubApi()
    vi.useFakeTimers()
    const wrapper = mount(AttributeDefinitionsAdminPage)
    await flushPromises()
    await wrapper.get('#attributes-search').setValue('not-present')
    await vi.advanceTimersByTimeAsync(300)
    await flushPromises()
    expect(wrapper.text()).toContain('No attribute definitions match your search.')
    await findButton(wrapper, 'Clear filters').trigger('click')
    await vi.advanceTimersByTimeAsync(300)
    await flushPromises()
    expect(wrapper.findAll('tbody tr')).toHaveLength(2)
    wrapper.unmount()
  })

  it('loads authoritative data types and retries explicit options/list failures', async () => {
    const options = { listError: true, optionsError: true }
    stubApi([], options)
    const wrapper = mount(AttributeDefinitionsAdminPage)
    await flushPromises()
    expect(wrapper.text()).toContain('Service unavailable')
    expect(wrapper.text()).toContain('Options unavailable')
    expect(wrapper.get('.create-button').attributes('disabled')).toBeDefined()
    options.listError = false
    options.optionsError = false
    await findButton(wrapper, 'Retry').trigger('click')
    await findButton(wrapper, 'Retry options').trigger('click')
    await flushPromises()
    expect(wrapper.text()).toContain('No attribute definitions')
    expect(wrapper.get('.create-button').attributes('disabled')).toBeUndefined()
    wrapper.unmount()
  })

  it('explains why creation needs an Asset Type rather than inventing an unassigned definition', async () => {
    stubApi([], { emptyTypes: true })
    const wrapper = mount(AttributeDefinitionsAdminPage)
    await flushPromises()
    expect(wrapper.text()).toContain('Create an Asset Type')
    expect(wrapper.get('.create-button').attributes('disabled')).toBeDefined()
    wrapper.unmount()
  })
})

describe('AttributeDefinitionForm defaults', () => {
  it.each<[AttributeDataType, string, unknown]>([
    ['integer', '0', 0],
    ['decimal', '12345678901234567890.1', '12345678901234567890.1'],
    ['string', '', ''],
    ['text', 'Notes', 'Notes'],
    ['date', '2028-02-29', '2028-02-29'],
    ['datetime', '2026-01-31T12:30:00Z', '2026-01-31T12:30:00Z'],
    ['json', '{"x":false}', { x: false }],
  ])('submits the typed %s default', async (dataType, text, expected) => {
    const fetchMock = stubApi()
    const wrapper = mount(AttributeDefinitionForm, {
      props: { definition: { ...base, data_type: dataType }, assetTypes, dataTypes },
    })
    await wrapper.get('#attribute-use-default').setValue(true)
    await wrapper.get('#attribute-default').setValue(text)
    await wrapper.get('form').trigger('submit')
    await flushPromises()
    const patch = fetchMock.mock.calls.find(([, init]) => init?.method === 'PATCH')!
    expect(JSON.parse(String(patch[1]?.body)).default_value).toEqual(expected)
    wrapper.unmount()
  })

  it('does not turn an unspecified boolean into false, but accepts an explicit false', async () => {
    const fetchMock = stubApi()
    const wrapper = mount(AttributeDefinitionForm, {
      props: { definition: { ...base, data_type: 'boolean' }, assetTypes, dataTypes },
      attachTo: document.body,
    })
    await wrapper.get('#attribute-use-default').setValue(true)
    await wrapper.get('form').trigger('submit')
    expect(wrapper.text()).toContain('Select true or false')
    expect(fetchMock).not.toHaveBeenCalled()
    await chooseSelectOption(wrapper, 'attribute-default', 'false')
    await wrapper.get('form').trigger('submit')
    await flushPromises()
    expect(JSON.parse(String(fetchMock.mock.calls[0][1]?.body)).default_value).toBe(false)
    wrapper.unmount()
  })

  it('rejects invalid typed defaults inline without a save request', async () => {
    const fetchMock = stubApi()
    const wrapper = mount(AttributeDefinitionForm, {
      props: { definition: base, assetTypes, dataTypes },
    })
    await wrapper.get('#attribute-use-default').setValue(true)
    await wrapper.get('#attribute-default').setValue('1.5')
    await wrapper.get('form').trigger('submit')
    expect(wrapper.get('[role="alert"]').text()).toContain('whole number')
    expect(fetchMock).not.toHaveBeenCalled()
    expect(wrapper.get('#attribute-default').attributes('aria-invalid')).toBe('true')
    await wrapper.get('#attribute-default').setValue('2')
    expect(wrapper.find('[role="alert"]').exists()).toBe(false)
    wrapper.unmount()
  })

  it('edits and validates multi-value defaults as typed arrays', async () => {
    const fetchMock = stubApi()
    const wrapper = mount(AttributeDefinitionForm, {
      props: {
        definition: { ...base, is_multi_value: true, default_value: [1, 2] },
        assetTypes,
        dataTypes,
      },
    })
    expect(wrapper.get('#attribute-default').element).toHaveProperty('value', '[\n  1,\n  2\n]')
    await wrapper.get('#attribute-default').setValue('[3,"invalid"]')
    await wrapper.get('form').trigger('submit')
    expect(wrapper.find('[role="alert"]').exists()).toBe(true)
    expect(fetchMock).not.toHaveBeenCalled()
    await wrapper.get('#attribute-default').setValue('[3,4]')
    await wrapper.get('form').trigger('submit')
    await flushPromises()
    expect(JSON.parse(String(fetchMock.mock.calls[0][1]?.body)).default_value).toEqual([3, 4])
    wrapper.unmount()
  })
})

// Each workflow starts with an independent explicit confirmation response.
vi.mock('../../composables/useActionConfirmation', () => ({ confirmAction: vi.fn() }))
beforeEach(() => vi.mocked(confirmAction).mockResolvedValue(true))
