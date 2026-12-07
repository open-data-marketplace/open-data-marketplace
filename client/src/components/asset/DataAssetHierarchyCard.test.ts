import { mount } from '@vue/test-utils'
import { describe, expect, it } from 'vitest'
import DataAssetHierarchyCard from './DataAssetHierarchyCard.vue'
import type { AssetHierarchyNode } from '../../services/generated/asset_hierarchy_node'

// Paths reflect API identities, including equal IDs in the separate Source System and Asset tables.
const path = ['source_system', 'catalog', 'database', 'schema', 'view', 'column'].map(
  (type, index): AssetHierarchyNode => ({
    id: index || 1,
    type,
    label: type === 'source_system' ? 'Source system' : type,
    name: `Actual ${type}`,
  }),
)

describe('physical data hierarchy', () => {
  it.each([1, 2, 3, 4, 5, 6])(
    'renders only the %i applicable levels and marks the current asset',
    (count) => {
      // A shorter path must not acquire fabricated intermediate levels or a self-link.
      const nodes = path
        .slice(0, count)
        .map((node, index) => ({ ...node, is_current: index === count - 1 }))
      const wrapper = mount(DataAssetHierarchyCard, { props: { nodes } })
      expect(wrapper.findAll('li')).toHaveLength(count)
      expect(wrapper.findAll('a')).toHaveLength(count - 1)
      expect(wrapper.get('[aria-current="page"]').element.tagName).toBe('DIV')
      expect(wrapper.get('[aria-current="page"]').text()).toContain('Current')
      expect(wrapper.get('.asset-hierarchy__badge').element.parentElement?.className).toBe(
        'asset-hierarchy__identity',
      )
      expect(wrapper.find('.asset-hierarchy__name-row .asset-hierarchy__badge').exists()).toBe(
        false,
      )
      expect(wrapper.findAll('a').map((link) => link.attributes('href'))).toEqual(
        nodes
          .slice(0, -1)
          .map((node) =>
            node.type === 'source_system'
              ? `#admin/technical-metadata/source-systems/${node.id}`
              : `#assets/${node.id}`,
          ),
      )
    },
  )

  it.each(['table', 'collection', 'field', 'volume', 'directory', 'file', 'system'])(
    'uses the actual %s kind without renaming it',
    (type) => {
      // The shared icon mapping handles both relational and other physical Asset kinds.
      const wrapper = mount(DataAssetHierarchyCard, {
        props: { nodes: [{ ...path[0], type, label: type, is_current: true }] },
      })
      expect(wrapper.get('.asset-hierarchy__type').text()).toBe(type)
      expect(wrapper.get('[data-asset-kind]').attributes('data-asset-kind')).toBe(type)
    },
  )

  it('preserves full long names and renders a partial path without broken links', () => {
    // Missing ancestors are omitted by the API; names remain display values, never route identities.
    const name = 'reference_mortgage_portfolio_banking_product'.repeat(4)
    const wrapper = mount(DataAssetHierarchyCard, {
      props: { nodes: [{ ...path[5], name, is_current: true }] },
    })
    expect(wrapper.get('.asset-hierarchy__name').attributes('title')).toBe(name)
    expect(wrapper.findAll('li')).toHaveLength(1)
    expect(wrapper.find('a').exists()).toBe(false)
  })

  it('shows compact loading and error states and hides an unsupported empty path', async () => {
    // An independent caller can keep its page usable while this optional context is unavailable.
    const wrapper = mount(DataAssetHierarchyCard, { props: { nodes: [], loading: true } })
    expect(wrapper.get('[role="status"]').text()).toContain('Loading data hierarchy')
    expect(wrapper.find('ol').exists()).toBe(false)
    await wrapper.setProps({ loading: false, error: 'Hierarchy unavailable.' })
    expect(wrapper.get('[role="alert"]').text()).toBe('Hierarchy unavailable.')
    await wrapper.setProps({ error: '' })
    expect(wrapper.find('article').exists()).toBe(false)
  })
})

it('uses the Source System theme independently from the physical Asset theme', () => {
  // Source registrations retain their green identity while all physical hierarchy levels use Asset blue.
  const wrapper = mount(DataAssetHierarchyCard, { props: { nodes: path } })
  expect(
    wrapper.findAll('.asset-hierarchy__icon').map((icon) => icon.attributes('data-entity-type')),
  ).toEqual(['source_system', ...Array(5).fill('data_asset')])
})
