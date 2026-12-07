import { describe, expect, it } from 'vitest'
import type { ExplorerGraph, ExplorerNode } from '../../services/dataExplorer'
import {
  connectionPaths,
  kindLabel,
  pathsTo,
  workspaceLane,
  visibleGraph,
  mappingCoverage,
  alignSemanticRanks,
  lineageEdgeRoute,
} from './explorerGraph'

function fixture(): ExplorerGraph {
  // Two implementations share one product; one column reaches it through its parent table.
  const node = (id: string, lane: ExplorerNode['lane']): ExplorerNode => ({
    id,
    lane,
    object_id: 1,
    kind: lane === 'physical' ? 'column' : 'business_object',
    name: id,
  })
  return {
    root_id: 'root',
    root_kind: 'business_object',
    root_object_id: 1,
    nodes: [
      node('root', 'business'),
      node('logical', 'logical'),
      node('column', 'physical'),
      node('table', 'physical'),
      node('product', 'product'),
      node('partial', 'physical'),
    ],
    edges: [
      {
        id: 'a',
        source: 'root',
        target: 'logical',
        relationship: 'represented_by',
        evidence: 'Explicit mapping',
      },
      {
        id: 'b',
        source: 'logical',
        target: 'column',
        relationship: 'implemented_by',
        evidence: 'Implementation',
      },
      {
        id: 'c',
        source: 'column',
        target: 'table',
        relationship: 'column_of',
        evidence: 'Parent table context',
      },
      {
        id: 'd',
        source: 'table',
        target: 'product',
        relationship: 'included_in',
        evidence: 'Parent table included; column exposure not specified',
      },
      {
        id: 'e',
        source: 'column',
        target: 'product',
        relationship: 'included_in',
        evidence: 'Explicit column inclusion',
      },
      {
        id: 'f',
        source: 'logical',
        target: 'partial',
        relationship: 'implemented_by',
        evidence: 'Unlinked asset',
      },
    ],
    counts_by_kind: {},
    counts: { business: 1, logical: 1, physical: 3, product: 1 },
    edge_limit: 400,
  }
}

describe('Data Explorer evidence paths', () => {
  it('keeps both converging paths to the same product', () => {
    // Distinct evidence stays inspectable even though the product has only one card.
    const paths = connectionPaths(fixture(), 'product')
    expect(paths.map((path) => path.names)).toEqual([
      'root → logical → column → table → product',
      'root → logical → column → product',
    ])
    expect(paths[0].evidence[paths[0].evidence.length - 1]).toContain(
      'column exposure not specified',
    )
  })
  it('highlights ancestors without unrelated branches or products', () => {
    // Selecting a physical asset preserves only its own connection back to the root.
    const result = pathsTo(fixture(), 'table')
    expect([...result.nodes].sort()).toEqual(['column', 'logical', 'root', 'table'])
    expect([...result.edges].sort()).toEqual(['a', 'b', 'c'])
  })
  it('retains root-only and partial selections', () => {
    // An empty relationship list still yields useful starting-context inspection.
    const graph = fixture()
    expect(connectionPaths({ ...graph, edges: [] }, 'root')).toEqual([
      { names: 'root', evidence: [] },
    ])
    expect(connectionPaths(graph, 'partial')[0].names).toBe('root → logical → partial')
  })
  it('uses actual physical kind labels', () => {
    // A column remains a Column instead of becoming a generic Asset card.
    expect(kindLabel(fixture().nodes[2])).toBe('Column')
  })
  it('guards cycles in an invalid adapter', () => {
    // Malformed future adapters cannot recursively freeze the inspector.
    const graph = fixture()
    graph.edges.push({
      id: 'cycle',
      source: 'product',
      target: 'column',
      relationship: 'implemented_by',
      evidence: 'invalid',
    })
    expect(connectionPaths(graph, 'product')).toHaveLength(2)
  })
  it('shares the Consumption band while preserving distinct Use Case identity', () => {
    // The workspace uses one orange band while counts and inspectors retain the catalogue kind.
    const caseNode: ExplorerNode = {
      id: 'use_case:1',
      object_id: 1,
      kind: 'use_case',
      lane: 'use_case',
      name: 'Underwriting',
    }
    expect(workspaceLane(caseNode)).toBe('product')
    expect(kindLabel(caseNode)).toBe('Use Case')
  })
  it('preserves product versions and both root paths to a registered Use Case', () => {
    // Shared consumption never replaces the exact entry by a different major version.
    const graph = fixture()
    graph.nodes.find((node) => node.id === 'product')!.version = '1.0.0'
    graph.nodes.push({
      id: 'use_case:1',
      object_id: 1,
      kind: 'use_case',
      lane: 'use_case',
      name: 'Underwriting',
    })
    graph.edges.push({
      id: 'registered',
      source: 'product',
      target: 'use_case:1',
      relationship: 'consumed_by',
      evidence: 'Registered consumption',
    })
    const paths = connectionPaths(graph, 'use_case:1')
    expect(paths).toHaveLength(2)
    expect(paths.every((path) => path.names.endsWith('product (1.0.0) → Underwriting'))).toBe(true)
    expect(pathsTo(graph, 'use_case:1').nodes.has('partial')).toBe(false)
  })
})

it('explains a readable Business representation upstream of a Logical root', () => {
  // Starting from a Logical concept retains directed evidence from its Business representation.
  const graph = fixture()
  graph.root_id = 'logical'
  graph.root_kind = 'logical_entity'
  expect(connectionPaths(graph, 'root')).toEqual([
    { names: 'root → logical', evidence: ['Explicit mapping'] },
  ])
  expect(pathsTo(graph, 'root').nodes).toEqual(new Set(['root', 'logical']))
  expect(pathsTo(graph, 'root').edges).toEqual(new Set(['a']))
})

it('explains every explicit upstream path into a Product starting subject', () => {
  // Product-root selection preserves both the direct column and parent-table membership paths.
  const graph = fixture()
  graph.root_id = 'product'
  graph.root_kind = 'data_product'
  expect(connectionPaths(graph, 'logical').map((path) => path.names)).toEqual([
    'logical → column → table → product',
    'logical → column → product',
  ])
  expect(pathsTo(graph, 'logical').nodes).toEqual(
    new Set(['logical', 'column', 'table', 'product']),
  )
  expect(pathsTo(graph, 'logical').nodes.has('partial')).toBe(false)
})

it('hides intermediate layers without inventing a bypass or changing recorded facts', () => {
  const graph = fixture()
  const visible = visibleGraph(graph, new Set(['business', 'physical', 'product']))
  expect(visible.nodes.some((node) => node.lane === 'logical')).toBe(false)
  expect(visible.edges.map((edge) => edge.id)).toEqual(['c', 'd', 'e'])
  expect(visible.edges.some((edge) => edge.source === 'root')).toBe(false)
  expect(graph.nodes.some((node) => node.lane === 'logical')).toBe(true)
  expect(visible.counts.logical).toBe(0)
  expect(visibleGraph(graph, new Set()).nodes).toEqual([])
})

it('filters branch focus by explicit reachability metadata, not domain names', () => {
  const graph = fixture()
  graph.nodes = graph.nodes.map((node) => ({
    ...node,
    domain: 'Same domain',
    branch_ids: node.id === 'partial' ? ['other'] : ['branch'],
  }))
  const focused = visibleGraph(
    graph,
    new Set(['business', 'logical', 'physical', 'product']),
    'branch',
  )
  expect(focused.nodes.some((node) => node.id === 'partial')).toBe(false)
  expect(focused.nodes.some((node) => node.id === 'product')).toBe(true)
  expect(focused.edges.some((edge) => edge.id === 'f')).toBe(false)
})

it('measures mapping coverage only along explicit business/logical/physical edges', () => {
  const graph = fixture()
  expect(mappingCoverage(graph, 'root')).toEqual({ layers: 3, gap: '' })
  expect(
    mappingCoverage(
      { ...graph, edges: graph.edges.filter((edge) => edge.relationship !== 'implemented_by') },
      'root',
    ),
  ).toEqual({ layers: 2, gap: 'No physical mapping' })
  expect(mappingCoverage({ ...graph, edges: [] }, 'root')).toEqual({
    layers: 1,
    gap: 'No logical mapping',
  })
})

it('routes native mappings around intervening adoption cards instead of obscuring them', () => {
  const positions = new Map([
    ['authority', { id: 'authority', x: 300, y: 0, width: 280, height: 100 }],
    ['reference', { id: 'reference', x: 300, y: 152, width: 280, height: 100 }],
    ['logical', { id: 'logical', x: 300, y: 304, width: 238, height: 84 }],
  ])
  const route = lineageEdgeRoute(
    {
      id: 'native',
      source: 'authority',
      target: 'logical',
      relationship: 'represented_by',
      evidence: 'Native mapping',
    },
    'Represented by',
    positions,
  )
  expect(route.points[0]).toEqual({ x: 440, y: 100 })
  expect(route.points[route.points.length - 1]).toEqual({ x: 419, y: 304 })
  expect(route.x + 'Represented by'.length * 3 + 8).toBeLessThan(300)
  expect(route.points.slice(1, -1).some((point) => point.x < 300)).toBe(true)
})

it('aligns semantic ranks without collisions and keeps exclusive implementations with a shifted branch', () => {
  const nodes: ExplorerNode[] = [
    { id: 'logical', object_id: 1, kind: 'logical_attribute', lane: 'logical', name: 'first_pep' },
    { id: 'partial', object_id: 2, kind: 'logical_attribute', lane: 'logical', name: 'second_pep' },
    { id: 'asset', object_id: 3, kind: 'column', lane: 'physical', name: 'is_pep' },
  ]
  const positions = new Map(
    nodes.map((node) => [
      node.id,
      { id: node.id, x: 194, y: node.id === 'partial' ? 200 : 100, width: 238, height: 84 },
    ]),
  )
  alignSemanticRanks(
    nodes,
    [
      {
        id: 'implementation',
        source: 'partial',
        target: 'asset',
        relationship: 'implemented_by',
        evidence: 'Explicit implementation',
      },
    ],
    positions,
    (node) => (node.lane === 'logical' ? 2 : 3),
  )
  const logical = positions.get('logical')!
  const partial = positions.get('partial')!
  const asset = positions.get('asset')!
  expect(logical.y).toBe(partial.y)
  expect(partial.x).toBeGreaterThan(logical.x + logical.width)
  expect(asset.x).toBe(partial.x)
  expect(asset.y).toBeGreaterThan(partial.y + partial.height)
})
