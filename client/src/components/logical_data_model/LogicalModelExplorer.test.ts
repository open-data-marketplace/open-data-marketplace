import { setAnonymousVisitor } from '../../services/accessState'
import { flushPromises, mount } from '@vue/test-utils'
import { afterEach, beforeEach, expect, it, vi } from 'vitest'
import Page from './LogicalModelExplorer.vue'
import { listLogicalEntities, listLogicalModelAttributes } from '../../services/logicalDataModels'
import { getLogicalExplorer } from '../../services/dataExplorer'
vi.mock('../../services/logicalDataModels', () => ({
  listLogicalEntities: vi.fn(),
  listLogicalModelAttributes: vi.fn(),
}))
vi.mock('../../services/dataExplorer', () => ({ getLogicalExplorer: vi.fn() }))
const model = {
  id: 3,
  name: 'Claims model',
  code: 'CLAIMS',
  status: 'published' as const,
  entity_count: 1,
  attribute_count: 2,
}
const entity = { id: 17, name: 'Claim', code: 'CLAIM', logical_data_model_id: 3 }
function mountPage() {
  // Test routing and subject coordination without loading a graph layout worker.
  return mount(Page, {
    props: { modelId: 3 },
    global: {
      stubs: {
        DataExplorer: {
          name: 'DataExplorer',
          props: ['rootId', 'adapter'],
          template: '<div data-explorer>{{ rootId }}</div>',
        },
        LogicalEntityFilter: true,
      },
    },
  })
}
beforeEach(() => {
  vi.clearAllMocks()
  window.history.replaceState(null, '', '/#logical-data-models/3/explorer?entity=17')
  vi.mocked(listLogicalModelAttributes).mockResolvedValue({
    model,
    selected_entity: entity,
    items: [],
    total: 0,
    offset: 0,
    limit: 1,
  })
  vi.mocked(listLogicalEntities).mockResolvedValue({
    model,
    items: [
      {
        ...entity,
        definition: null,
        status: 'published',
        ordinal: 0,
        attribute_count: 2,
        primary_identifier_attribute_count: 0,
        foreign_identifier_attribute_count: 0,
      },
    ],
    total: 1,
    offset: 0,
    limit: 1,
  })
})
afterEach(() => window.history.replaceState(null, '', '/'))
it('preserves the Entity selected on the Attribute page', async () => {
  const page = mountPage()
  await flushPromises()
  expect(page.get('[data-explorer]').text()).toBe('17')
  expect(page.get('.logical-model-workspace__tabs [aria-current="page"]').text()).toBe(
    'Data Explorer',
  )
  const graph = page.findComponent({ name: 'DataExplorer' })
  await graph.props('adapter')(17)
  expect(getLogicalExplorer).toHaveBeenCalledWith(3, 'logical_entity', 17, undefined)
  expect(page.get('a[href="#logical-data-models/3/attributes?entity=17"]').text()).toContain(
    'Choose an Attribute',
  )
  page.unmount()
})
it('opens the exact Attribute identity instead of its parent Entity', async () => {
  window.history.replaceState(null, '', '/#logical-data-models/3/explorer?entity=17&attribute=31')
  const page = mountPage()
  await flushPromises()
  expect(page.get('[data-explorer]').text()).toBe('31')
  await page.findComponent({ name: 'DataExplorer' }).props('adapter')(31)
  expect(getLogicalExplorer).toHaveBeenCalledWith(3, 'logical_attribute', 31, undefined)
  page.unmount()
})
it('chooses the first visible Entity for a model-wide visit', async () => {
  window.history.replaceState(null, '', '/#logical-data-models/3/explorer')
  const page = mountPage()
  await flushPromises()
  expect(page.get('[data-explorer]').text()).toBe('17')
  expect(listLogicalEntities).toHaveBeenCalledWith(3, { limit: 1 }, expect.any(AbortSignal))
  page.unmount()
})
it('distinguishes an empty model from a failed read', async () => {
  window.history.replaceState(null, '', '/#logical-data-models/3/explorer')
  vi.mocked(listLogicalEntities).mockResolvedValue({
    model,
    items: [],
    total: 0,
    offset: 0,
    limit: 1,
  })
  let page = mountPage()
  await flushPromises()
  expect(page.text()).toContain('No published Entities are visible')
  expect(page.find('[data-explorer]').exists()).toBe(false)
  page.unmount()
  vi.mocked(listLogicalEntities).mockRejectedValue(new Error('Model could not be loaded'))
  page = mountPage()
  await flushPromises()
  expect(page.get('[role="alert"]').text()).toContain('Model could not be loaded')
  page.unmount()
})

it('keeps anonymous Logical exploration available without an AI Mapper tab', async () => {
  // Public metadata visits reuse model context and the graph while AI mapping remains signed-in.
  setAnonymousVisitor(true)
  const wrapper = mountPage()
  try {
    await flushPromises()
    expect(wrapper.find('[data-explorer]').exists()).toBe(true)
    expect(wrapper.find('a[href*="ai-mapper"]').exists()).toBe(false)
  } finally {
    wrapper.unmount()
    setAnonymousVisitor(false)
  }
})
