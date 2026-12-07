import { DOMWrapper, flushPromises, mount } from '@vue/test-utils'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { ApiError } from '../../services/auth'
import { listLogicalEntities, listLogicalModelAttributes } from '../../services/logicalDataModels'
import type { LogicalEntityBrowsePage } from '../../services/generated/logical_entity_browse_page'
import type { LogicalModelAttributeBrowsePage } from '../../services/generated/logical_model_attribute_browse_page'
import LogicalEntitiesOverview from './LogicalEntitiesOverview.vue'
import LogicalEntityAttributes from './LogicalEntityAttributes.vue'
import LogicalEntityFilter from './LogicalEntityFilter.vue'
import { flushAsyncViews } from '../../testUtils'

vi.mock('../../services/logicalDataModels', () => ({
  listLogicalEntities: vi.fn(),
  listLogicalModelAttributes: vi.fn(),
}))
const entities = (): LogicalEntityBrowsePage => ({
  model: {
    id: 7,
    name: 'Policy model',
    code: 'POLICY',
    status: 'published',
    entity_count: 9,
    attribute_count: 64,
  },
  items: [
    {
      id: 11,
      logical_data_model_id: 7,
      name: 'Policy',
      code: 'POLICY',
      definition: 'Agreed coverage.',
      status: 'published',
      ordinal: 0,
      attribute_count: 8,
      primary_identifier_attribute_count: 1,
      foreign_identifier_attribute_count: 2,
    },
  ],
  total: 1,
  offset: 0,
  limit: 25,
})
const attributes = (): LogicalModelAttributeBrowsePage => ({
  model: entities().model,
  selected_entity: null,
  items: [
    {
      id: 31,
      logical_entity_id: 11,
      name: 'Policy ID',
      code: 'POLICY_ID',
      definition: null,
      ordinal: 0,
      data_type: 'VARCHAR',
      display_type: 'VARCHAR(64)',
      entity: { id: 11, logical_data_model_id: 7, name: 'Policy', code: 'POLICY' },
      length: 64,
      precision: null,
      scale: null,
      is_primary_identifier: true,
      is_foreign_identifier: true,
      is_mandatory: true,
      is_functionally_mandatory: false,
      is_personal_data: false,
      gdpr_rating: null,
      status: 'published',
      logical_data_type: null,
    },
  ],
  total: 1,
  offset: 0,
  limit: 25,
})
beforeEach(() => {
  vi.clearAllMocks()
  sessionStorage.clear()
  window.history.replaceState(null, '', '/#logical-data-models/7/entities')
  vi.mocked(listLogicalEntities).mockResolvedValue(entities())
  vi.mocked(listLogicalModelAttributes).mockResolvedValue(attributes())
})
afterEach(() => vi.useRealTimers())

describe('Logical Entities workspace', () => {
  it('uses the shared model hero and links both entity controls to one scoped destination', async () => {
    const wrapper = mount(LogicalEntitiesOverview, { props: { modelId: 7 } })
    await flushPromises()
    expect(wrapper.get('h1').text()).toBe('Policy model')
    expect(wrapper.get('.logical-model-workspace__counts').text()).toBe(
      '9 entities · 64 attributes',
    )
    expect(wrapper.get('.logical-model-workspace__tabs [aria-current="page"]').text()).toBe(
      'Entities',
    )
    expect(wrapper.get('.logical-entities__name').attributes('href')).toBe(
      '#logical-data-models/7/entities/11',
    )
    expect(wrapper.get('.logical-entities__action').attributes('href')).toBe(
      '#logical-data-models/7/attributes?entity=11',
    )
    expect(wrapper.get('tbody').text()).toContain('1 primary · 2 foreign')
    expect(wrapper.get('abbr').attributes('title')).toContain('not numbers of keys')
    expect(wrapper.get('.entity-hero--bleed').attributes('data-hero-family')).toBe(
      'logical-data-model',
    )
    expect(wrapper.get('.app-breadcrumb').attributes('data-breadcrumb-placement')).toBe(
      'integrated',
    )
    const navigation = wrapper.get('.marketplace-page-navigation')
    const panel = wrapper.get('.logical-model-workspace__panel')
    expect(navigation.attributes('data-navigation-scope')).toBe('page')
    expect(panel.find('.marketplace-page-navigation').exists()).toBe(false)
    expect(panel.find('.logical-entities__content').exists()).toBe(true)
    wrapper.unmount()
  })
  it('searches the full server collection, resets the page and retains model-wide counts', async () => {
    window.history.replaceState(null, '', '/#logical-data-models/7/entities?q=old&offset=25')
    vi.mocked(listLogicalEntities).mockResolvedValue({ ...entities(), total: 42, offset: 25 })
    const wrapper = mount(LogicalEntitiesOverview, { props: { modelId: 7 } })
    await flushPromises()
    expect(listLogicalEntities).toHaveBeenLastCalledWith(
      7,
      { search: 'old', offset: 25, limit: 25 },
      expect.any(AbortSignal),
    )
    vi.useFakeTimers()
    await wrapper.get('input').setValue('coverage')
    await vi.advanceTimersByTimeAsync(250)
    await flushPromises()
    expect(listLogicalEntities).toHaveBeenLastCalledWith(
      7,
      { search: 'coverage', offset: 0, limit: 25 },
      expect.any(AbortSignal),
    )
    expect(wrapper.get('.logical-model-workspace__counts').text()).toBe(
      '9 entities · 64 attributes',
    )
    expect(window.location.hash).toContain('q=coverage')
    expect(window.location.hash).not.toContain('offset=')
    await wrapper.get('[aria-label="Page 2"]').trigger('click')
    await flushPromises()
    expect(listLogicalEntities).toHaveBeenLastCalledWith(
      7,
      expect.objectContaining({ offset: 25 }),
      expect.any(AbortSignal),
    )
    expect(wrapper.text()).toContain('Showing 26–26 of 42 entities')
    wrapper.unmount()
  })
  it('invalidates old results as soon as typing starts and aborts on unmount', async () => {
    let resolve!: (value: LogicalEntityBrowsePage) => void
    vi.mocked(listLogicalEntities).mockReturnValueOnce(
      new Promise((done) => {
        resolve = done
      }),
    )
    const wrapper = mount(LogicalEntitiesOverview, { props: { modelId: 7 } })
    const signal = vi.mocked(listLogicalEntities).mock.calls[0][2]
    vi.useFakeTimers()
    await wrapper.get('input').setValue('new')
    resolve({ ...entities(), items: [{ ...entities().items[0], name: 'Stale entity' }] })
    await flushPromises()
    expect(wrapper.text()).not.toContain('Stale entity')
    expect(signal?.aborted).toBe(true)
    await vi.advanceTimersByTimeAsync(250)
    await flushPromises()
    const latest = vi.mocked(listLogicalEntities).mock.calls[1][2]
    wrapper.unmount()
    expect(latest?.aborted).toBe(true)
  })
  it('preserves zero counts, optional fallbacks and safe metadata text', async () => {
    const page = entities()
    page.items[0] = {
      ...page.items[0],
      code: '',
      definition: '<img src=x onerror=alert(1)>',
      attribute_count: 0,
      primary_identifier_attribute_count: 0,
      foreign_identifier_attribute_count: 0,
    }
    vi.mocked(listLogicalEntities).mockResolvedValue(page)
    const wrapper = mount(LogicalEntitiesOverview, { props: { modelId: 7 } })
    await flushPromises()
    expect(wrapper.get('tbody').text()).toContain('0')
    expect(wrapper.get('tbody').text()).toContain('—')
    expect(wrapper.get('tbody').text()).toContain('<img src=x')
    expect(wrapper.find('tbody img').exists()).toBe(false)
    expect(wrapper.find('.logical-entities__code').exists()).toBe(false)
    wrapper.unmount()
  })
  it.each([401, 403, 404, 500])(
    'shows an explicit %s failure, not successful zero counts, and supports Retry',
    async (status) => {
      vi.mocked(listLogicalEntities).mockRejectedValueOnce(new ApiError('Failed', status))
      const wrapper = mount(LogicalEntitiesOverview, { props: { modelId: 7 } })
      await flushPromises()
      expect(wrapper.get('[role="alert"]').text()).toMatch(
        /Sign in|permission|not available|could not be loaded/,
      )
      expect(wrapper.text()).not.toContain('0 entities')
      expect(wrapper.find('.logical-model-workspace__counts').exists()).toBe(false)
      await wrapper.get('[role="alert"] button').trigger('click')
      await flushPromises()
      expect(wrapper.get('tbody').text()).toContain('Policy')
      wrapper.unmount()
    },
  )
  it('shows an empty model and no matches with a working clear action', async () => {
    vi.mocked(listLogicalEntities).mockResolvedValue({ ...entities(), items: [], total: 0 })
    const wrapper = mount(LogicalEntitiesOverview, { props: { modelId: 7 } })
    await flushPromises()
    expect(wrapper.text()).toContain('No entities yet')
    expect(wrapper.text()).toContain('0 entities')
    vi.useFakeTimers()
    await wrapper.get('input').setValue('missing')
    await vi.advanceTimersByTimeAsync(250)
    await flushPromises()
    expect(wrapper.text()).toContain('No matching entities')
    await wrapper.get('.logical-entities__reset').trigger('click')
    await flushPromises()
    expect(wrapper.get<HTMLInputElement>('input').element.value).toBe('')
    expect(listLogicalEntities).toHaveBeenLastCalledWith(
      7,
      expect.objectContaining({ search: undefined, offset: 0 }),
      expect.any(AbortSignal),
    )
    wrapper.unmount()
  })
  it('opens the unfiltered Attributes tab as the complete model-wide collection', async () => {
    window.history.replaceState(null, '', '/#logical-data-models/7/attributes')
    const wrapper = mount(LogicalEntitiesOverview, {
      props: { modelId: 7, chooseForAttributes: true },
    })
    await flushPromises()
    expect(wrapper.get('.logical-model-workspace__tabs [aria-current]').text()).toBe('Attributes')
    expect(wrapper.get('h2').text()).toBe('Attributes (1)')
    expect(listLogicalModelAttributes).toHaveBeenCalledWith(
      7,
      expect.objectContaining({ entityId: undefined, identifier: 'all', offset: 0, limit: 10 }),
      expect.any(AbortSignal),
    )
    expect(listLogicalEntities).not.toHaveBeenCalled()
    wrapper.unmount()
  })
})

describe('Model-wide Attributes overview', () => {
  it('changes identifier designation with accessible select controls and resets the page', async () => {
    window.history.replaceState(null, '', '/#logical-data-models/7/attributes?offset=10')
    vi.mocked(listLogicalModelAttributes).mockResolvedValue({ ...attributes(), total: 32 })
    const wrapper = mount(LogicalEntityAttributes, {
      props: { modelId: 7 },
      attachTo: document.body,
    })
    await flushPromises()
    await wrapper.get('#logical-attribute-identifier').trigger('click')
    await flushPromises()
    const menu = new DOMWrapper(document.body)
    await menu
      .findAll('[role="option"]')
      .find((option) => option.text() === 'Foreign identifier')!
      .trigger('click')
    await flushPromises()
    expect(listLogicalModelAttributes).toHaveBeenLastCalledWith(
      7,
      expect.objectContaining({ identifier: 'foreign', offset: 0 }),
      expect.any(AbortSignal),
    )
    expect(window.location.hash).toContain('identifier=foreign')
    wrapper.unmount()
  })
  it('restores a bookmarked Entity selection through the lazy browse feature', async () => {
    vi.mocked(listLogicalModelAttributes).mockResolvedValue({
      ...attributes(),
      selected_entity: attributes().items[0].entity,
    })

    window.history.replaceState(null, '', '/#logical-data-models/7/attributes?entity=11')
    const wrapper = mount(LogicalEntitiesOverview, {
      props: { modelId: 7, chooseForAttributes: true, routeQuery: 'entity=11' },
    })
    await flushPromises()
    expect(wrapper.get('h2').text()).toBe('Attributes (1)')
    expect(wrapper.get('#logical-attribute-entity').text()).toContain('Policy (POLICY)')
    expect(listLogicalModelAttributes).toHaveBeenCalledWith(
      7,
      expect.objectContaining({ entityId: 11, offset: 0, limit: 10 }),
      expect.any(AbortSignal),
    )
    expect(listLogicalEntities).not.toHaveBeenCalled()
    wrapper.unmount()
  })
  it('restores search and Entity filters with real Entity links, canonical datatype and both badges', async () => {
    window.history.replaceState(null, '', '/#logical-data-models/7/attributes?entity=11&q=ID')
    const wrapper = mount(LogicalEntityAttributes, { props: { modelId: 7 } })
    await flushPromises()
    expect(listLogicalModelAttributes).toHaveBeenCalledWith(
      7,
      { search: 'ID', entityId: 11, identifier: 'all', offset: 0, limit: 10 },
      expect.any(AbortSignal),
    )
    expect(wrapper.get('h1').text()).toBe('Policy model')
    expect(wrapper.get('h2').text()).toBe('Attributes (1)')
    expect(wrapper.get('tbody [aria-label="Primary identifier"]').text()).toBe('PK')
    expect(wrapper.get('tbody [aria-label="Foreign identifier"]').text()).toBe('FK')
    expect(wrapper.get('tbody').text()).toContain('VARCHAR(64)')
    expect(wrapper.get('.logical-attributes__entity').attributes('href')).toBe(
      '#logical-data-models/7/entities/11',
    )
    expect(wrapper.get('.logical-model-workspace__tabs [aria-current]').attributes('href')).toBe(
      '#logical-data-models/7/attributes',
    )
    expect(window.location.hash).toContain('entity=11')
    wrapper.unmount()
  })
  it('surfaces a wrong-model or inaccessible Entity as a scope error', async () => {
    window.history.replaceState(null, '', '/#logical-data-models/7/attributes?entity=99')
    vi.mocked(listLogicalModelAttributes).mockRejectedValue(new ApiError('Wrong model', 404))
    const wrapper = mount(LogicalEntityAttributes, { props: { modelId: 7 } })
    await flushPromises()
    expect(wrapper.get('[role="alert"]').text()).toContain('not available')
    expect(wrapper.find('tbody').exists()).toBe(false)
    wrapper.unmount()
  })
  it.each(['invalid', '-1', '0', '1.5', '9007199254740992'])(
    'rejects invalid supplied Entity %s rather than falling back to all Entities',
    async (entity) => {
      window.history.replaceState(null, '', `/#logical-data-models/7/attributes?entity=${entity}`)
      const wrapper = mount(LogicalEntityAttributes, { props: { modelId: 7 } })
      await flushPromises()
      expect(wrapper.get('[role="alert"]').text()).toContain('invalid')
      expect(listLogicalModelAttributes).not.toHaveBeenCalled()
      await wrapper.get('.logical-attributes__reset').trigger('click')
      await flushPromises()
      expect(listLogicalModelAttributes).toHaveBeenCalledWith(
        7,
        expect.objectContaining({ entityId: undefined }),
        expect.any(AbortSignal),
      )
      wrapper.unmount()
    },
  )
  it('combines search, Entity and identifier filters, pages on the server, and resets all controls', async () => {
    window.history.replaceState(
      null,
      '',
      '/#logical-data-models/7/attributes?entity=11&identifier=both&q=ID&offset=10',
    )
    vi.mocked(listLogicalModelAttributes).mockResolvedValue({
      ...attributes(),
      total: 32,
      offset: 10,
    })
    const wrapper = mount(LogicalEntityAttributes, { props: { modelId: 7 } })
    await flushPromises()
    expect(listLogicalModelAttributes).toHaveBeenLastCalledWith(
      7,
      { search: 'ID', entityId: 11, identifier: 'both', offset: 10, limit: 10 },
      expect.any(AbortSignal),
    )
    await wrapper.get('[aria-label="Page 3"]').trigger('click')
    await flushPromises()
    expect(listLogicalModelAttributes).toHaveBeenLastCalledWith(
      7,
      expect.objectContaining({ offset: 20 }),
      expect.any(AbortSignal),
    )
    vi.useFakeTimers()
    await wrapper.get('input').setValue('coverage')
    await vi.advanceTimersByTimeAsync(250)
    await flushPromises()
    expect(listLogicalModelAttributes).toHaveBeenLastCalledWith(
      7,
      expect.objectContaining({ search: 'coverage', entityId: 11, identifier: 'both', offset: 0 }),
      expect.any(AbortSignal),
    )
    expect(window.location.hash).toContain('identifier=both')
    expect(wrapper.get('.logical-model-workspace__counts').text()).toBe(
      '9 entities · 64 attributes',
    )
    await wrapper.get('.logical-attributes__reset').trigger('click')
    await flushPromises()
    expect(listLogicalModelAttributes).toHaveBeenLastCalledWith(
      7,
      { search: undefined, entityId: undefined, identifier: 'all', offset: 0, limit: 10 },
      expect.any(AbortSignal),
    )
    expect(window.location.hash).toBe('#logical-data-models/7/attributes')
    wrapper.unmount()
  })
  it('renders duplicate Attribute names separately and preserves unknown runtime flags without inventing types', async () => {
    const original = attributes()
    vi.mocked(listLogicalModelAttributes).mockResolvedValue({
      ...original,
      total: 2,
      items: [
        original.items[0],
        JSON.parse(
          JSON.stringify({
            ...original.items[0],
            id: 32,
            logical_entity_id: 12,
            entity: { ...original.items[0].entity, id: 12, name: 'Coverage' },
            code: '',
            data_type: null,
            display_type: null,
            is_mandatory: null,
            is_primary_identifier: null,
            is_foreign_identifier: null,
            definition: '<img src=x onerror=alert(1)>',
          }),
        ),
      ],
    })
    const wrapper = mount(LogicalEntityAttributes, { props: { modelId: 7 } })
    await flushPromises()
    expect(wrapper.findAll('tbody tr')).toHaveLength(2)
    expect(wrapper.findAll('.logical-attributes__name').map((row) => row.text())).toEqual([
      'Policy ID',
      'Policy ID',
    ])
    const row = wrapper.findAll('tbody tr')[1]
    expect(row.get('.logical-attributes__type').text()).toBe('—')
    expect(row.findAll('td')[5].text()).toBe('—')
    expect(row.find('[aria-label="Identifier designation unavailable"]').exists()).toBe(true)
    expect(row.find('img').exists()).toBe(false)
    expect(row.text()).toContain('<img src=x')
    wrapper.unmount()
  })
  it('aborts superseded Attribute reads immediately and ignores late results before search debounce', async () => {
    let resolve!: (value: LogicalModelAttributeBrowsePage) => void
    vi.mocked(listLogicalModelAttributes).mockReturnValueOnce(
      new Promise((done) => {
        resolve = done
      }),
    )
    const wrapper = mount(LogicalEntityAttributes, { props: { modelId: 7 } })
    const signal = vi.mocked(listLogicalModelAttributes).mock.calls[0][2]
    vi.useFakeTimers()
    await wrapper.get('input').setValue('new')
    resolve({ ...attributes(), items: [{ ...attributes().items[0], name: 'Stale attribute' }] })
    await flushPromises()
    expect(wrapper.text()).not.toContain('Stale attribute')
    expect(signal?.aborted).toBe(true)
    await vi.advanceTimersByTimeAsync(250)
    await flushPromises()
    expect(wrapper.get('tbody').text()).toContain('Policy ID')
    wrapper.unmount()
  })
  it.each([401, 403, 404, 422, 500])('shows an explicit %s error and can retry', async (status) => {
    vi.mocked(listLogicalModelAttributes).mockRejectedValueOnce(new ApiError('failed', status))
    const wrapper = mount(LogicalEntityAttributes, { props: { modelId: 7 } })
    await flushPromises()
    expect(wrapper.get('[role="alert"]').text()).toMatch(
      /Sign in|permission|not available|invalid|could not be loaded/,
    )
    expect(wrapper.text()).not.toContain('0 attributes')
    await wrapper.get('[role="alert"] button').trigger('click')
    await flushPromises()
    expect(wrapper.find('tbody').exists()).toBe(true)
    wrapper.unmount()
  })
  it('distinguishes an empty model from no matches and offers a complete reset', async () => {
    vi.mocked(listLogicalModelAttributes).mockResolvedValue({
      ...attributes(),
      items: [],
      total: 0,
    })
    const wrapper = mount(LogicalEntityAttributes, { props: { modelId: 7 } })
    await flushPromises()
    expect(wrapper.text()).toContain('No attributes yet')
    expect(wrapper.find('.metadata-pagination').exists()).toBe(false)
    vi.useFakeTimers()
    await wrapper.get('input').setValue('missing')
    await vi.advanceTimersByTimeAsync(250)
    await flushPromises()
    expect(wrapper.text()).toContain('No matching attributes')
    await wrapper.get('.logical-attributes__state button').trigger('click')
    await flushPromises()
    expect(wrapper.text()).toContain('No attributes yet')
    wrapper.unmount()
  })
})

describe('Model-scoped Entity selector', () => {
  it('paginates the complete Entity collection and disambiguates names by code', async () => {
    vi.mocked(listLogicalEntities)
      .mockResolvedValueOnce({ ...entities(), total: 26 })
      .mockResolvedValueOnce({
        ...entities(),
        total: 26,
        offset: 25,
        items: [{ ...entities().items[0], id: 12, name: 'Policy', code: 'OTHER_POLICY' }],
      })
    const wrapper = mount(LogicalEntityFilter, {
      props: { modelId: 7, modelValue: '', selected: null },
      attachTo: document.body,
    })
    await wrapper.get('#logical-attribute-entity').trigger('click')
    await flushPromises()
    const menu = new DOMWrapper(document.body)
    expect(menu.text()).toContain('Entity: Policy (POLICY)')
    expect(listLogicalEntities).toHaveBeenLastCalledWith(
      7,
      { search: undefined, offset: 0, limit: 25 },
      expect.any(AbortSignal),
    )
    await menu
      .findAll('button')
      .find((button) => button.text() === 'Next entities')!
      .trigger('click')
    await flushPromises()
    expect(listLogicalEntities).toHaveBeenLastCalledWith(
      7,
      { search: undefined, offset: 25, limit: 25 },
      expect.any(AbortSignal),
    )
    await menu
      .findAll('[role="option"]')
      .find((option) => option.text().includes('OTHER_POLICY'))!
      .trigger('click')
    expect(wrapper.emitted('update:modelValue')).toEqual([['12']])
    wrapper.unmount()
  })
  it('surfaces option lookup failures with Retry while retaining the selected Entity', async () => {
    vi.mocked(listLogicalEntities).mockRejectedValueOnce(new ApiError('failed', 500))
    const wrapper = mount(LogicalEntityFilter, {
      props: { modelId: 7, modelValue: '11', selected: attributes().items[0].entity },
      attachTo: document.body,
    })
    await wrapper.get('#logical-attribute-entity').trigger('click')
    await flushAsyncViews()
    const menu = new DOMWrapper(document.body)
    expect(menu.text()).toContain('Options could not be loaded')
    expect(wrapper.get('#logical-attribute-entity').text()).toContain('Policy (POLICY)')
    await menu
      .findAll('button')
      .find((button) => button.text() === 'Retry')!
      .trigger('click')
    await flushPromises()
    expect(menu.text()).toContain('Entity: Policy (POLICY)')
    wrapper.unmount()
  })
})
