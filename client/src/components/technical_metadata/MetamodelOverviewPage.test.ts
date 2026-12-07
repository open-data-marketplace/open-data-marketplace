import { flushPromises, mount } from '@vue/test-utils'
import { beforeEach, describe, expect, it, vi } from 'vitest'
import type { AssetType } from '../../services/assetTypes'
import type { AssetRelationshipType } from '../../services/assetRelationshipTypes'
import type { AssetAttributeTypePage } from '../../services/generated/asset_attribute_type_page'
import AppSelect from '../shared/AppSelect.vue'
import MetamodelOverviewPage from './MetamodelOverviewPage.vue'

const api = vi.hoisted(() => ({
  assets: vi.fn(),
  relationships: vi.fn(),
  attributes: vi.fn(),
}))
vi.mock('../../services/assetTypes', () => ({ listAllAssetTypes: api.assets }))
vi.mock('../../services/assetRelationshipTypes', () => ({
  listAllAssetRelationshipTypes: api.relationships,
}))
vi.mock('../../services/assets', () => ({ listAssetAttributeTypes: api.attributes }))

// Keep fixture IDs independent of the installed metamodel.
const column = { id: 11, code: 'column', name: 'Column', is_active: true } as AssetType
const table = { id: 32, code: 'table', name: 'Table', is_active: true } as AssetType
const contains = {
  id: 42,
  code: 'contains',
  name: 'Contains',
  is_active: true,
  constraints: [{ source_asset_type_id: table.id, target_asset_type_id: column.id }],
} as AssetRelationshipType
const flow = {
  id: 44,
  code: 'data_flow',
  name: 'Data Flow',
  is_active: true,
  allow_self: false,
  constraints: [{ source_asset_type_id: column.id, target_asset_type_id: column.id }],
} as AssetRelationshipType

describe('Metamodel overview', () => {
  beforeEach(() => {
    vi.resetAllMocks()
    api.assets.mockResolvedValue([table, column])
    api.relationships.mockResolvedValue([
      contains,
      flow,
      { id: 55, code: 'related', name: 'Related', is_active: true, constraints: [] },
    ])
    api.attributes.mockResolvedValue({ items: [], total: 0 })
  })

  it('uses the same directional pairs in graph and table and identifies unrestricted types', async () => {
    const wrapper = mount(MetamodelOverviewPage)
    await flushPromises()
    expect(wrapper.get('h3').text()).toBe('Direct connections to Column')
    expect(wrapper.findAll('path[marker-end]')).toHaveLength(1)
    expect(api.attributes).toHaveBeenCalledWith(column.id, true)
    expect(wrapper.get('.metamodel-graph').text()).not.toContain('Inactive')

    wrapper.findAllComponents(AppSelect)[1]?.vm.$emit('update:modelValue', null)
    await flushPromises()
    expect(wrapper.findAll('path[marker-end]')).toHaveLength(2)
    expect(wrapper.get('.metamodel__notice').text()).toContain('Related')
    await wrapper.get('.metamodel__switch button:last-child').trigger('click')
    expect(
      wrapper.findAll('tbody tr').map((row) => row.findAll('td').map((cell) => cell.text())),
    ).toEqual([
      ['Table', 'Contains', 'Column'],
      ['Column', 'Data Flow', 'Column'],
    ])
  })

  it('loads attributes for the selected node and ignores an earlier response', async () => {
    let finishColumn: (page: AssetAttributeTypePage) => void = () => {}
    api.attributes.mockImplementationOnce(
      () =>
        new Promise<AssetAttributeTypePage>((resolve) => {
          finishColumn = resolve
        }),
    )
    api.attributes.mockResolvedValueOnce({
      items: [{ id: 3, name: 'Table Definition', data_type: 'string', is_active: true }],
      total: 1,
    })
    const wrapper = mount(MetamodelOverviewPage)
    await flushPromises()
    await wrapper.get('.metamodel-graph button[title="Table"]').trigger('click')
    await flushPromises()
    expect(wrapper.get('#metamodel-selected').text()).toBe('Table')
    expect(wrapper.get('dl').text()).toContain('Table DefinitionString')
    finishColumn({ items: [], total: 0 })
    await flushPromises()
    expect(wrapper.get('dl').text()).toContain('Table DefinitionString')
  })

  it('offers independent retry for an unavailable attribute list', async () => {
    api.attributes.mockRejectedValueOnce(new Error('Unavailable'))
    const wrapper = mount(MetamodelOverviewPage)
    await flushPromises()
    expect(wrapper.get('[role="alert"]').text()).toContain('Attribute definitions')
    expect(wrapper.findAll('path[marker-end]')).toHaveLength(1)
    await wrapper.get('.metamodel__details .secondary-button').trigger('click')
    await flushPromises()
    expect(wrapper.get('.metamodel__details').text()).toContain('No attribute definitions')
  })
})
