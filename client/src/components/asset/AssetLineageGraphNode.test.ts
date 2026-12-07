import { mount } from '@vue/test-utils'
import { describe, expect, it } from 'vitest'
import type { LineageNode } from '../../services/generated/lineage_node'
import AssetLineageGraphNode from './AssetLineageGraphNode.vue'

function asset(overrides: Partial<LineageNode> = {}): LineageNode {
  return {
    id: 12,
    name: 'customer_id',
    display_name: null,
    asset_type: { id: 2, code: 'column', name: 'Column', icon: null },
    status: 'active',
    source_system: {
      id: 3,
      code: 'warehouse',
      name: 'Customer warehouse',
      source_type: 'mysql',
      environment: null,
      is_active: true,
    },
    external_qualified_name: 'warehouse.analytics.customer.customer_id',
    catalog: { id: 4, name: 'analytics', display_name: null },
    schema: { id: 5, name: 'customer', display_name: null },
    table: { id: 6, name: 'customers', display_name: 'Customer records' },
    distance: 1,
    direction: 'upstream',
    ...overrides,
  }
}

describe('AssetLineageGraphNode', () => {
  const global = { stubs: { Handle: true } }

  it('shows a column with its real table hierarchy and lineage distance', () => {
    const wrapper = mount(AssetLineageGraphNode, {
      global,
      props: { asset: asset(), focused: false, inspected: false, dimmed: false },
    })

    expect(wrapper.find('.lineage-asset-card__catalog').text()).toBe('analytics')
    expect(wrapper.find('.lineage-asset-card__context').text()).toBe('customer · Customer records')
    expect(wrapper.find('.lineage-asset-card__name').text()).toBe('customer_id')
    expect(wrapper.text()).toContain('Customer warehouse')
    expect(wrapper.text()).toContain('1 hop')
  })

  it('distinguishes the starting asset and inspected asset states', () => {
    const wrapper = mount(AssetLineageGraphNode, {
      global,
      props: {
        asset: asset({ direction: 'root', distance: 0 }),
        focused: true,
        inspected: true,
        dimmed: false,
      },
    })

    expect(wrapper.classes()).toContain('lineage-asset-card--focused')
    expect(wrapper.classes()).toContain('lineage-asset-card--inspected')
    expect(wrapper.text()).toContain('Starting asset')
  })

  it('retains the full long asset name for inspection while marking unrelated nodes dimmed', () => {
    const longName = 'customer_identifier_for_the_regional_reporting_pipeline'
    const wrapper = mount(AssetLineageGraphNode, {
      global,
      props: {
        asset: asset({ name: longName, external_qualified_name: `warehouse.${longName}` }),
        focused: false,
        inspected: false,
        dimmed: true,
      },
    })

    expect(wrapper.find('.lineage-asset-card__name').attributes('title')).toBe(longName)
    expect(wrapper.find('.lineage-asset-card').attributes('title')).toBe(`warehouse.${longName}`)
    expect(wrapper.classes()).toContain('lineage-asset-card--dimmed')
  })
})
