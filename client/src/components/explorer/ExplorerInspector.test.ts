import { mount } from '@vue/test-utils'
import { expect, it } from 'vitest'
import type { ExplorerGraph, ExplorerNode } from '../../services/dataExplorer'
import Inspector from './ExplorerInspector.vue'

const product: ExplorerNode = {
  id: 'product:38',
  object_id: 38,
  kind: 'data_product',
  lane: 'product',
  name: 'Mortgage Risk Data',
  version: '1.0.0',
  route: 'data-products/38',
}
const useCase: ExplorerNode = {
  id: 'use_case:13',
  object_id: 13,
  kind: 'use_case',
  lane: 'use_case',
  name: 'Mortgage underwriting',
  route: 'use-cases/13',
}
const graph: ExplorerGraph = {
  root_id: useCase.id,
  root_kind: 'use_case',
  root_object_id: 13,
  nodes: [product, useCase],
  edges: [
    {
      id: 'registered',
      source: product.id,
      target: useCase.id,
      relationship: 'consumed_by',
      evidence: 'Registration does not prove actual data access',
    },
  ],
  counts: { product: 1, use_case: 1 },
  counts_by_kind: { data_product: 1, use_case: 1 },
}

it('uses the canonical Product detail route for a legacy graph destination', () => {
  // Product hash destinations are UI routes; HTTP API paths retain their data-products prefix.
  const wrapper = mount(Inspector, { props: { graph, node: product } })
  expect(wrapper.get('a').attributes('href')).toBe('#products/38')
  expect(wrapper.get('a').text()).toBe('Open product')
  wrapper.unmount()
})
it('does not invent a navigation action when the server omits its destination', () => {
  const wrapper = mount(Inspector, { props: { graph, node: { ...product, route: null } } })
  expect(wrapper.find('a').exists()).toBe(false)
  wrapper.unmount()
})
it('lists exact registered Product versions in the Use Case inspector', () => {
  // Registered relationships remain distinct from a claim of actual data access.
  const wrapper = mount(Inspector, { props: { graph, node: useCase } })
  expect(wrapper.text()).toContain('Registered Data Products')
  expect(wrapper.text()).toContain('Mortgage Risk Data (1.0.0)')
  expect(wrapper.text()).toContain('Registration does not prove actual data access')
  expect(wrapper.get('a').attributes('href')).toBe('#use-cases/13')
  wrapper.unmount()
})
