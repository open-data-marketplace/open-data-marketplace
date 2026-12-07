import { describe, expect, it } from 'vitest'
import { assetBreadcrumbs, sourceSystemBreadcrumbs } from './assetBreadcrumbs'
import type { AssetHierarchyNode } from '../../services/generated/asset_hierarchy_node'

describe('physical Asset hero breadcrumb', () => {
  it.each([
    ['source_system', 'catalog'],
    ['source_system', 'catalog', 'database', 'schema'],
    ['source_system', 'catalog', 'schema', 'table'],
    ['source_system', 'database', 'view'],
    ['source_system', 'catalog', 'schema', 'table', 'column'],
    ['source_system', 'database', 'collection', 'field'],
    ['source_system', 'schema', 'volume', 'directory', 'file'],
  ])('uses the exact ordered path %j', (...types) => {
    // Every source family supplies its actual levels, rather than a fixed relational template.
    const nodes: AssetHierarchyNode[] = types.map((type, index) => ({
      id: index + 1,
      type,
      label: type,
      name: `Actual ${type}`,
      is_current: index === types.length - 1,
    }))
    const assets = nodes.filter((node) => node.type !== 'source_system')
    const items = assetBreadcrumbs(nodes)
    expect(items.map((item) => item.label)).toEqual([
      'Home',
      'Data assets',
      ...assets.map((node) => node.name),
    ])
    expect(items[0]?.href).toBe('#discover')
    expect(items[1]?.href).toBe('#assets')
    expect(items.slice(2).map((item) => [item.entityType, item.assetType])).toEqual(
      assets.map((node) => ['data_asset', node.type]),
    )
    expect(items[items.length - 1]).toMatchObject({ current: true, href: undefined })
    expect(items.slice(2, -1).map((item) => item.href)).toEqual(
      assets.slice(0, -1).map((node) => `#assets/${node.id}`),
    )
  })

  it('retains only authorized partial nodes and matches the current hero title', () => {
    // A missing Source or Schema stays absent; even punctuation in names is display-only.
    const name = 'Current.column/with.a.very_long_name'.repeat(4)
    const items = assetBreadcrumbs(
      [
        { id: 31, type: 'catalog', label: 'Catalog', name: 'Catalog/name.with.dots' },
        { id: 54, type: 'column', label: 'Column', name: 'Original name', is_current: true },
      ],
      name,
    )
    expect(items.map((item) => item.label)).toEqual([
      'Home',
      'Data assets',
      'Catalog/name.with.dots',
      name,
    ])
    expect(items[2]?.href).toBe('#assets/31')
    expect(items[items.length - 1]?.href).toBeUndefined()
  })

  it('keeps application context during loading and a safe current fallback when no path exists', () => {
    // Loading must not briefly manufacture a physical node or derive a route from its name.
    expect(assetBreadcrumbs([]).map((item) => item.label)).toEqual(['Home', 'Data assets'])
    const fallback = assetBreadcrumbs([], 'Custom asset')
    expect(fallback[fallback.length - 1]).toEqual({ label: 'Custom asset' })
  })
})

describe('Source system breadcrumbs', () => {
  it('returns through Source systems and identifies the current source', () => {
    // Source catalogue and management readers share the same return destination.
    expect(sourceSystemBreadcrumbs('Enterprise Unity Catalog demo')).toEqual([
      { label: 'Home', href: '#discover' },
      { label: 'Source systems', href: '#admin/technical-metadata/source-systems' },
      { label: 'Enterprise Unity Catalog demo', entityType: 'source_system', current: true },
    ])
    expect(sourceSystemBreadcrumbs().map((item) => item.label)).toEqual(['Home', 'Source systems'])
  })
  it('does not mutate the path used by the Asset hierarchy card', () => {
    // Removing a Source from navigation must not remove its identity from the hierarchy evidence.
    const nodes: AssetHierarchyNode[] = [
      { id: 2, type: 'source_system', label: 'Source system', name: 'Source' },
      { id: 5, type: 'column', label: 'Column', name: 'Column', is_current: true },
    ]
    expect(assetBreadcrumbs(nodes).map((item) => item.label)).toEqual([
      'Home',
      'Data assets',
      'Column',
    ])
    expect(nodes[0]?.type).toBe('source_system')
    expect(nodes).toHaveLength(2)
    expect(assetBreadcrumbs(nodes.slice(0, 1), 'Fallback asset').map((item) => item.label)).toEqual(
      ['Home', 'Data assets', 'Fallback asset'],
    )
  })
})
