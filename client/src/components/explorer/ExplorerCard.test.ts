import { mount } from '@vue/test-utils'
import { afterEach, expect, it, vi } from 'vitest'
import { Position, type GraphNode } from '@vue-flow/core'
import type { ExplorerNode } from '../../services/dataExplorer'
import ExplorerCard from './ExplorerCard.vue'
import ExplorerEdge from './ExplorerEdge.vue'
import { relationshipLabels } from './explorerGraph'

const authority: ExplorerNode = {
  id: 'business:518',
  object_id: 518,
  kind: 'business_attribute',
  lane: 'business',
  name: 'Politically Exposed Person Indicator',
  context: 'AMLR',
  domain: 'Customer',
  collection: { id: 20, name: 'AMLR' },
  owner: 'Eva',
  status: 'published',
  route: 'business-terms/518',
  adopted_collections: [{ id: 21, name: 'Banking' }],
}
afterEach(() => document.body.replaceChildren())

it('renders authoritative governance and authorized adoption context in the shared hover card', async () => {
  const wrapper = mount(ExplorerCard, { props: { node: authority }, attachTo: document.body })
  expect(wrapper.text()).toContain('Authoritative')
  expect(wrapper.classes()).toContain('explorer-card-container--business')
  await wrapper.get('[aria-haspopup="dialog"]').trigger('focus')
  expect(document.querySelector('[role="dialog"]')?.textContent).toContain(
    'Used in other collections',
  )
  expect(document.querySelector('a[href="#business-layer/collections/21"]')?.textContent).toBe(
    'Banking',
  )
  wrapper.unmount()
})

it('keeps imported nodes green and reuses the original-item popup without nesting buttons', async () => {
  const node: ExplorerNode = {
    ...authority,
    id: 'business:793',
    object_id: 793,
    context: 'Banking',
    collection: { id: 21, name: 'Banking' },
    is_imported: true,
    referenced_business_concept_id: 518,
    origin: {
      collection: { id: 20, name: 'AMLR' },
      data_domain: { id: 10, name: 'Customer' },
      owner: { id: 2, display_name: 'Eva' },
      archived: false,
    },
  }
  const wrapper = mount(ExplorerCard, {
    props: { node, note: 'Mapping coverage 3/3 layers' },
    attachTo: document.body,
  })
  expect(wrapper.get('.explorer-card').classes()).toContain('explorer-tone--business')
  expect(wrapper.find('button button').exists()).toBe(false)
  expect(wrapper.text()).toContain('Imported')
  expect(wrapper.text()).toContain('Mapping coverage 3/3 layers')
  await wrapper.get('[aria-haspopup="dialog"]').trigger('focus')
  expect(document.querySelector('[role="dialog"]')?.textContent).toContain('Imported reference')
  expect(document.querySelector('a[href="#business-terms/518"]')?.textContent).toBe(node.name)
  expect(document.querySelector('[role="dialog"]')?.textContent).toContain('Eva')
  wrapper.unmount()
})

it.each(Object.entries(relationshipLabels))(
  'keeps %s edge semantics and dashes only the reference pointer',
  (relationship, label) => {
    const sourceNode: GraphNode = {
      id: 'a',
      position: { x: 0, y: 0 },
      computedPosition: { x: 0, y: 0, z: 0 },
      dimensions: { width: 280, height: 100 },
      handleBounds: { source: [], target: [] },
      isParent: false,
      selected: false,
      resizing: false,
      dragging: false,
      data: {},
      events: {},
      type: 'explorer',
    }
    const on = vi.fn(() => ({ off: vi.fn() }))
    const wrapper = mount(ExplorerEdge, {
      props: {
        id: 'edge',
        type: 'explorer',
        sourceNode,
        targetNode: { ...sourceNode, id: 'b' },
        sourcePosition: Position.Bottom,
        targetPosition: Position.Top,
        markerStart: '',
        markerEnd: '',
        events: {
          click: on,
          doubleClick: on,
          mouseEnter: on,
          mouseMove: on,
          mouseLeave: on,
          contextMenu: on,
          update: on,
          updateStart: on,
          updateEnd: on,
        },
        source: 'a',
        target: 'b',
        sourceX: 0,
        sourceY: 0,
        targetX: 100,
        targetY: 100,
        data: {
          path: 'M 0 0 L 100 100',
          label,
          x: 50,
          y: 50,
          dimmed: false,
          imported: relationship === 'imported_into',
        },
      },
      global: {
        stubs: {
          BaseEdge: { props: ['path'], template: '<path :d="path" />' },
          EdgeLabelRenderer: { template: '<g><slot /></g>' },
        },
      },
    })
    expect(wrapper.text()).toContain(label)
    expect(
      wrapper.find('path').attributes('style')?.includes('stroke-dasharray: 6 4') ?? false,
    ).toBe(relationship === 'imported_into')
    wrapper.unmount()
  },
)
