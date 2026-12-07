import { defineComponent } from 'vue'
import { mount } from '@vue/test-utils'
import { expect, it, vi } from 'vitest'
import { flushAsyncViews } from '../../testUtils'
import type { ExplorerGraph } from '../../services/dataExplorer'
import DataExplorer from './DataExplorer.vue'

vi.mock('elkjs/lib/elk-api.js', () => ({
  default: class {
    async layout(graph: { children: { id: string; width: number; height: number }[] }) {
      return {
        ...graph,
        width: 900,
        height: 600,
        children: graph.children.map((node, index) => ({
          ...node,
          x: index * 300,
          y: index * 150,
        })),
      }
    }
    terminateWorker() {}
  },
}))
const flow = defineComponent({
  name: 'VueFlow',
  props: ['nodes', 'edges'],
  template:
    '<div><slot name="zoom-pane" /><button v-for="node in nodes" :key="node.id" class="fixture-node" :aria-pressed="Boolean(node.selected)" @click="node.data.select()">{{ node.data.node.name }}</button></div>',
})
const graph: ExplorerGraph = {
  root_id: 'business:1',
  root_object_id: 1,
  root_kind: 'business_attribute',
  selected_business_id: 'business:2',
  nodes: [
    {
      id: 'business:1',
      object_id: 1,
      name: 'Authority',
      kind: 'business_attribute',
      lane: 'business',
      collection: { id: 1, name: 'AMLR' },
      branch_ids: ['business:1'],
    },
    {
      id: 'business:2',
      object_id: 2,
      name: 'Local implementation',
      context: 'Banking',
      kind: 'business_attribute',
      lane: 'business',
      is_imported: true,
      collection: { id: 2, name: 'Banking' },
      branch_ids: ['business:2'],
      route: 'business-terms/2',
    },
    {
      id: 'logical:3',
      object_id: 3,
      name: 'local_pep',
      kind: 'logical_attribute',
      lane: 'logical',
      branch_ids: ['business:2'],
    },
  ],
  edges: [
    {
      id: 'import',
      source: 'business:1',
      target: 'business:2',
      relationship: 'imported_into',
      evidence: 'Stored pointer',
    },
    {
      id: 'map',
      source: 'business:2',
      target: 'logical:3',
      relationship: 'represented_by',
      evidence: 'Active local mapping',
    },
  ],
  counts: {},
  counts_by_kind: {},
}
it('switches views, hides layers without shortcuts, updates counts and preserves explicit focus/navigation', async () => {
  const adapter = vi.fn().mockResolvedValue(graph)
  const wrapper = mount(DataExplorer, {
    props: { rootId: 2, adapter, referenceLineage: true },
    global: { stubs: { VueFlow: flow } },
  })
  try {
    await flushAsyncViews()
    expect(adapter).toHaveBeenLastCalledWith(2, expect.any(AbortSignal), 'local')
    expect(wrapper.get('.fixture-node[aria-pressed="true"]').text()).toBe('Local implementation')
    expect(wrapper.get('.explorer-inspection-overlay h3').text()).toBe('Local implementation')
    expect(wrapper.get('[aria-label="Graph legend"]').text()).toContain('Imported into')
    expect(wrapper.find('[aria-label="Graph minimap"]').exists()).toBe(true)
    expect(wrapper.find('[aria-label="Zoom in"]').exists()).toBe(true)
    await wrapper.get('select').setValue('cross_domain')
    await flushAsyncViews()
    expect(adapter).toHaveBeenLastCalledWith(2, expect.any(AbortSignal), 'cross_domain')
    expect(wrapper.find('.explorer-inspection-overlay').exists()).toBe(false)
    await wrapper.findAll('input[type="checkbox"]')[1].setValue(false)
    await flushAsyncViews()
    expect(wrapper.findComponent(flow).props('nodes')).toHaveLength(2)
    expect(
      wrapper
        .findComponent(flow)
        .props('edges')
        .map((edge: { id: string }) => edge.id),
    ).toEqual(['import'])
    expect(wrapper.get('.data-explorer__summary').text()).toContain('0 Logical')
    await wrapper.findAll('.fixture-node')[1].trigger('click')
    expect(wrapper.get('.explorer-inspection-overlay a').attributes('href')).toBe(
      '#business-terms/2',
    )
    await wrapper.get('button[aria-label="Close node details"]').trigger('click')
    expect(wrapper.find('.explorer-inspection-overlay').exists()).toBe(false)
    await wrapper.findAll('.fixture-node')[1].trigger('click')
    const focus = wrapper
      .findAll('button')
      .find((button) => button.text() === 'Focus branch: Banking')!
    await focus.trigger('click')
    await flushAsyncViews()
    expect(wrapper.text()).toContain('Back to cross-domain view')
    await wrapper.setProps({ rootId: 3 })
    await flushAsyncViews()
    expect(adapter).toHaveBeenCalledTimes(3)
    expect(adapter).toHaveBeenLastCalledWith(3, expect.any(AbortSignal), 'local')
  } finally {
    wrapper.unmount()
  }
})
