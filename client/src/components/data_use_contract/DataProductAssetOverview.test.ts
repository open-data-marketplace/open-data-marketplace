import { mount } from '@vue/test-utils'
import { describe, expect, it } from 'vitest'
import type { DataProductAssetOverviewItem } from '../../services/generated/data_product_asset_overview_item'
import DataProductAssetOverview from './DataProductAssetOverview.vue'

describe('DataProductAssetOverview', () => {
  it('shows only populated types, human labels, and formatted counts', () => {
    const items: DataProductAssetOverviewItem[] = [
      { asset_type: 'table', label: 'Table', count: 1250 },
      { asset_type: 'schema', label: 'Schema', count: 0 },
    ]
    const wrapper = mount(DataProductAssetOverview, { props: { items } })
    expect(wrapper.text()).toContain('Tables')
    expect(wrapper.text()).toContain('1,250')
    expect(wrapper.text()).not.toContain('Schemas')
  })

  it('shows a real-data summary when more than six asset types are available', () => {
    const items = Array.from({ length: 7 }, (_, index) => ({
      asset_type: `custom_${index}`,
      label: `Custom ${index}`,
      count: index + 1,
    }))
    const wrapper = mount(DataProductAssetOverview, { props: { items } })
    expect(wrapper.findAll('li.product-assets__row')).toHaveLength(6)
    expect(wrapper.text()).toContain('+1 more asset types')
  })

  it('shows an empty state when no assets are linked', () => {
    const wrapper = mount(DataProductAssetOverview, { props: { items: [] } })
    expect(wrapper.text()).toContain('No assets are currently linked')
    expect(wrapper.find('ul').exists()).toBe(false)
  })
})
