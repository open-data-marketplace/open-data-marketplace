import { confirmAction } from '../../composables/useActionConfirmation'
import { flushPromises, mount } from '@vue/test-utils'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import RelationshipTypesAdminPage from './RelationshipTypesAdminPage.vue'
import AssetRelationshipTypeForm from './AssetRelationshipTypeForm.vue'
import AssetTypeCombinations from './AssetTypeCombinations.vue'
import { chooseSelectOption } from '../../testUtils'
import type { AssetRelationshipType } from '../../services/assetRelationshipTypes'

const timestamps = { created_at: '2026-01-01T00:00:00', updated_at: '2026-01-01T00:00:00' }
const baseType: AssetRelationshipType = {
  ...timestamps,
  id: 1,
  name: 'Contains',
  code: 'contains',
  description: 'Structural containment.',
  is_active: true,
  is_system_default: true,
  allow_self: false,
  constraints: [{ source_asset_type_id: 1, target_asset_type_id: 2 }],
}
const customType: AssetRelationshipType = {
  ...baseType,
  id: 2,
  name: 'Relates',
  code: 'relates',
  is_system_default: false,
  allow_self: true,
  constraints: [],
}
const assetTypes = [
  {
    ...timestamps,
    id: 1,
    name: 'Schema',
    code: 'schema',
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
    name: 'Table',
    code: 'table',
    description: null,
    icon: null,
    is_active: true,
    is_system_default: true,
    sort_order: 2,
    asset_count: 0,
  },
]
const json = (body: unknown, status = 200) =>
  new Response(JSON.stringify(body), { status, headers: { 'Content-Type': 'application/json' } })
function stubApi(
  initial = [baseType, customType],
  options: { listError?: boolean; saveError?: string; assetError?: boolean } = {},
) {
  const records = initial.map((item) => ({ ...item }))
  const fetchMock = vi.fn(async (input: string, init?: RequestInit) => {
    const url = new URL(input, 'http://localhost')
    if (url.pathname === '/api/asset-types') {
      return options.assetError
        ? json({ detail: 'Options unavailable' }, 503)
        : json({ items: assetTypes, total: assetTypes.length })
    }
    if (url.pathname === '/api/asset-relationship-types' && init?.method === 'GET') {
      if (options.listError) return json({ detail: 'Service unavailable' }, 503)
      const search = url.searchParams.get('search')?.toLowerCase() ?? ''
      const active = url.searchParams.get('active')
      const matches = records.filter(
        (item) =>
          `${item.name} ${item.code} ${item.description}`.toLowerCase().includes(search) &&
          (active === null || item.is_active === (active === 'true')),
      )
      const offset = Number(url.searchParams.get('offset') ?? 0)
      const limit = Number(url.searchParams.get('limit') ?? 12)
      return json({ items: matches.slice(offset, offset + limit), total: matches.length })
    }
    if (options.saveError) return json({ detail: options.saveError }, 409)
    if (init?.method === 'POST') {
      const created = { ...customType, ...JSON.parse(String(init.body)), id: 3 }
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

describe('RelationshipTypesAdminPage', () => {
  it('shows real definitions, constraint counts, unrestricted and self status', async () => {
    stubApi()
    const wrapper = mount(RelationshipTypesAdminPage)
    await flushPromises()
    expect(wrapper.get('tbody').text()).toContain('Contains')
    expect(wrapper.get('tbody').text()).toContain('1 combination')
    expect(wrapper.get('tbody').text()).toContain('0 (Unrestricted)')
    expect(wrapper.get('tbody').text()).toContain('Not allowed')
    expect(wrapper.get('tbody').text()).toContain('Allowed')
    expect(wrapper.get('tbody').text()).toContain('Active')
    expect(wrapper.text()).toContain('Showing 1–2 of 2 relationship types')
    wrapper.unmount()
  })

  it('views directional combinations without opening the editor', async () => {
    stubApi()
    const wrapper = mount(RelationshipTypesAdminPage)
    await flushPromises()
    await wrapper.get('[aria-label="View combinations for Contains"]').trigger('click')
    expect(wrapper.find('form.relationship-type-form').exists()).toBe(false)
    const row = wrapper.get('.combination-row')
    expect(row.findAll('span').map((item) => item.text())).toEqual(['Schema', 'to', 'Table'])
    expect(row.findAll('button')).toHaveLength(0)
    await findButton(wrapper, 'Close combinations').trigger('click')
    expect(wrapper.find('.relationship-combinations-detail').exists()).toBe(false)
    wrapper.unmount()
  })

  it('searches, filters and clears through server query parameters', async () => {
    const fetchMock = stubApi()
    vi.useFakeTimers()
    const wrapper = mount(RelationshipTypesAdminPage, { attachTo: document.body })
    await flushPromises()
    await wrapper.get('#relationship-types-search').setValue('relates')
    await vi.advanceTimersByTimeAsync(300)
    await flushPromises()
    expect(wrapper.get('tbody').text()).not.toContain('Contains')
    await chooseSelectOption(wrapper, 'status-filter', 'Inactive')
    expect(wrapper.text()).toContain('No relationship types match your search.')
    const calls = fetchMock.mock.calls.filter(([url]) =>
      url.startsWith('/api/asset-relationship-types'),
    )
    const params = new URL(calls[calls.length - 1][0], 'http://localhost').searchParams
    expect(params.get('search')).toBe('relates')
    expect(params.get('active')).toBe('false')
    await findButton(wrapper, 'Clear filters').trigger('click')
    await vi.advanceTimersByTimeAsync(300)
    await flushPromises()
    expect(wrapper.get('tbody').text()).toContain('Contains')
    wrapper.unmount()
  })

  it('paginates before fetching the next server page', async () => {
    const fetchMock = stubApi(
      Array.from({ length: 13 }, (_, index) => ({
        ...customType,
        id: index + 1,
        name: `Relates ${index + 1}`,
      })),
    )
    const wrapper = mount(RelationshipTypesAdminPage)
    await flushPromises()
    expect(wrapper.findAll('tbody tr')).toHaveLength(12)
    await wrapper.get('[aria-label="Page 2"]').trigger('click')
    await flushPromises()
    expect(wrapper.text()).toContain('Showing 13–13 of 13 relationship types')
    expect(fetchMock.mock.calls[fetchMock.mock.calls.length - 1][0]).toContain('offset=12')
    wrapper.unmount()
  })

  it('creates one semantic type with multiple directional combinations', async () => {
    const fetchMock = stubApi([])
    const wrapper = mount(RelationshipTypesAdminPage, { attachTo: document.body })
    await flushPromises()
    expect(wrapper.text()).toContain('No relationship types defined')
    await wrapper.get('.metadata-management__header .create-button').trigger('click')
    await wrapper.get('#relationship-type-name').setValue('Depends on')
    await wrapper.get('#relationship-type-code').setValue('depends_on')
    await findButton(wrapper, 'Add combination').trigger('click')
    expect(wrapper.get('.save-button').attributes('disabled')).toBeDefined()
    await chooseSelectOption(wrapper, 'relationship-source-type', 'Schema')
    await chooseSelectOption(wrapper, 'relationship-target-type', 'Table')
    await findButton(wrapper, 'Add').trigger('click')
    await findButton(wrapper, 'Add combination').trigger('click')
    await chooseSelectOption(wrapper, 'relationship-source-type', 'Table')
    await chooseSelectOption(wrapper, 'relationship-target-type', 'Schema')
    await findButton(wrapper, 'Add').trigger('click')
    await wrapper.get('form').trigger('submit')
    await flushPromises()
    const posts = fetchMock.mock.calls.filter(([, init]) => init?.method === 'POST')
    expect(posts).toHaveLength(1)
    expect(JSON.parse(String(posts[0][1]!.body))).toMatchObject({
      name: 'Depends on',
      code: 'depends_on',
      allow_self: false,
      constraints: [
        { source_asset_type_id: 1, target_asset_type_id: 2 },
        { source_asset_type_id: 2, target_asset_type_id: 1 },
      ],
    })
    expect(wrapper.get('tbody').text()).toContain('2 combinations')
    wrapper.unmount()
  })

  it('loads every Asset Type page, not only the first hundred options', async () => {
    const fetchMock = stubApi()
    const original = fetchMock.getMockImplementation()!
    fetchMock.mockImplementation(async (input, init) => {
      const url = new URL(input, 'http://localhost')
      if (url.pathname === '/api/asset-types') {
        const offset = Number(url.searchParams.get('offset') ?? 0)
        const entries = Array.from({ length: 101 }, (_, id) => ({
          ...assetTypes[0],
          id: id + 1,
          name: `Asset ${id + 1}`,
        }))
        return json({ items: entries.slice(offset, offset + 100), total: 101 })
      }
      return original(input, init)
    })
    const wrapper = mount(RelationshipTypesAdminPage, { attachTo: document.body })
    await flushPromises()
    await wrapper.get('.metadata-management__header .create-button').trigger('click')
    await findButton(wrapper, 'Add combination').trigger('click')
    await chooseSelectOption(wrapper, 'relationship-source-type', 'Asset 101')
    expect(wrapper.get('#relationship-source-type').text()).toContain('Asset 101')
    wrapper.unmount()
  })

  it('preserves code and system default activation rules when editing', async () => {
    const fetchMock = stubApi()
    const wrapper = mount(RelationshipTypesAdminPage)
    await flushPromises()
    expect(wrapper.get('[aria-label="Deactivate Contains"]').attributes('disabled')).toBeDefined()
    await wrapper.get('[aria-label="Edit Contains"]').trigger('click')
    expect(wrapper.get('#relationship-type-code').attributes('disabled')).toBeDefined()
    expect(wrapper.get('#relationship-type-active').attributes('disabled')).toBeDefined()
    await wrapper.get('#relationship-type-name').setValue('Contains renamed')
    await wrapper.get('[aria-label="Remove Schema to Table"]').trigger('click')
    expect(wrapper.text()).toContain('unrestricted')
    await wrapper.get('form').trigger('submit')
    await flushPromises()
    const patch = fetchMock.mock.calls.find(([, init]) => init?.method === 'PATCH')
    expect(JSON.parse(String(patch?.[1]?.body))).toEqual({
      name: 'Contains renamed',
      description: baseType.description,
      allow_self: false,
      is_active: true,
      constraints: [],
    })
    wrapper.unmount()
  })

  it('confirms deactivation, keeps the record, and supports activation', async () => {
    const fetchMock = stubApi()
    const confirm = vi.mocked(confirmAction).mockResolvedValue(false)
    const wrapper = mount(RelationshipTypesAdminPage)
    await flushPromises()
    await wrapper.get('[aria-label="Deactivate Relates"]').trigger('click')
    expect(fetchMock.mock.calls.some(([, init]) => init?.method === 'DELETE')).toBe(false)
    confirm.mockResolvedValue(true)
    await wrapper.get('[aria-label="Deactivate Relates"]').trigger('click')
    await flushPromises()
    expect(wrapper.get('tbody').text()).toContain('Inactive')
    await wrapper.get('[aria-label="Activate Relates"]').trigger('click')
    await flushPromises()
    expect(
      fetchMock.mock.calls.some(
        ([, init]) => init?.method === 'PATCH' && JSON.parse(String(init.body)).is_active === true,
      ),
    ).toBe(true)
    wrapper.unmount()
  })

  it('shows backend protection errors without discarding the form or combinations', async () => {
    stubApi([customType], {
      saveError: 'Self-relationship setting cannot change while relationships use this type',
    })
    const wrapper = mount(RelationshipTypesAdminPage)
    await flushPromises()
    await wrapper.get('[aria-label="Edit Relates"]').trigger('click')
    await wrapper.get('#relationship-type-self').setValue(false)
    await wrapper.get('form').trigger('submit')
    await flushPromises()
    expect(wrapper.get('[role="alert"]').text()).toContain(
      'Self-relationship setting cannot change',
    )
    expect(wrapper.find('form').exists()).toBe(true)
    expect(wrapper.get('#relationship-type-self').element).toHaveProperty('checked', false)
    wrapper.unmount()
  })

  it('shows failed lists with retry and failed Asset Types with disabled editing', async () => {
    const options = { listError: true, assetError: true }
    stubApi([], options)
    const wrapper = mount(RelationshipTypesAdminPage)
    await flushPromises()
    expect(wrapper.text()).toContain('Service unavailable')
    expect(wrapper.text()).toContain('Options unavailable')
    expect(wrapper.get('.create-button').attributes('disabled')).toBeDefined()
    options.listError = false
    options.assetError = false
    await findButton(wrapper, 'Retry').trigger('click')
    await findButton(wrapper, 'Retry Asset Types').trigger('click')
    await flushPromises()
    expect(wrapper.text()).toContain('No relationship types defined')
    expect(wrapper.get('.create-button').attributes('disabled')).toBeUndefined()
    wrapper.unmount()
  })
})

describe('AssetTypeCombinations', () => {
  it('validates required selections and duplicate directional pairs', async () => {
    const pair = { source_asset_type_id: 1, target_asset_type_id: 2 }
    const wrapper = mount(AssetTypeCombinations, {
      props: { modelValue: [pair], assetTypes },
      attachTo: document.body,
    })
    await findButton(wrapper, 'Add combination').trigger('click')
    await findButton(wrapper, 'Add').trigger('click')
    expect(wrapper.get('[role="alert"]').text()).toContain('Select both')
    await chooseSelectOption(wrapper, 'relationship-source-type', 'Schema')
    await chooseSelectOption(wrapper, 'relationship-target-type', 'Table')
    await findButton(wrapper, 'Add').trigger('click')
    expect(wrapper.get('[role="alert"]').text()).toContain('already exists')
    expect(wrapper.emitted('update:modelValue')).toBeUndefined()
    wrapper.unmount()
  })

  it('allows same-type pairs for distinct Assets even when allow_self is false', async () => {
    const wrapper = mount(AssetRelationshipTypeForm, {
      props: { relationshipType: null, assetTypes },
      attachTo: document.body,
    })
    await findButton(wrapper, 'Add combination').trigger('click')
    await chooseSelectOption(wrapper, 'relationship-source-type', 'Table')
    await chooseSelectOption(wrapper, 'relationship-target-type', 'Table')
    await findButton(wrapper, 'Add').trigger('click')
    expect(wrapper.findAll('.combination-row')).toHaveLength(1)
    expect(wrapper.find('[role="alert"]').exists()).toBe(false)
    expect(wrapper.get('#relationship-type-self').element).toHaveProperty('checked', false)
    wrapper.unmount()
  })
})

// Each workflow starts with an independent explicit confirmation response.
vi.mock('../../composables/useActionConfirmation', () => ({ confirmAction: vi.fn() }))
beforeEach(() => vi.mocked(confirmAction).mockResolvedValue(true))
