import { describe, expect, it } from 'vitest'
import type { CanonicalGraphEdge, CanonicalGraphNode, TermGraph } from '../../../services/termGraph'
import {
  appendPage,
  buildDisplay,
  createExpansion,
  expansionState,
  filterGraph,
  glossariesInGraph,
  glossaryModel,
  mergeExpansions,
  typesInGraph,
} from './graphModel'

const node = (id: number, more = 0, isRoot = false): CanonicalGraphNode => ({
  id,
  name: `T${id}`,
  definition_preview: '',
  glossary_id: 1,
  glossary_name: 'G',
  published_revision_id: id,
  distance_from_root: isRoot ? 0 : 1,
  is_root: isRoot,
  more_neighbors: more,
})
const edge = (id: number, s: number, t: number, type = 1, label = 'owns'): CanonicalGraphEdge => ({
  id,
  source_term_id: s,
  target_term_id: t,
  relationship_type_id: type,
  type_key: label,
  type_label: label,
  type_inverse_label: null,
  owning_glossary_id: 1,
  direction: 'outgoing',
})
const response = (
  root: number,
  nodes: CanonicalGraphNode[],
  edges: CanonicalGraphEdge[],
  next: string | null = null,
): TermGraph => ({
  mode: 'term_neighborhood',
  root_id: root,
  nodes,
  edges,
  limits: {
    depth: 1,
    node_limit: 100,
    edge_limit: 200,
    direction: 'both',
    relationship_type_ids: [],
  },
  truncation: { truncated: next !== null, reasons: [], next_cursor: next },
})

describe('graphModel', () => {
  const rootPage = createExpansion(
    response(1, [node(1, 0, true), node(2, 3), node(3)], [edge(10, 1, 2), edge(11, 3, 1)]),
  )
  const childPage = createExpansion(
    response(2, [node(2, 0, true), node(4)], [edge(12, 2, 4), edge(10, 1, 2)]),
  )

  it('merges expansions and recomputes direction against the explorer root', () => {
    const graph = mergeExpansions(
      1,
      new Map([
        [1, rootPage],
        [2, childPage],
      ]),
    )
    expect([...graph.nodes.keys()].sort()).toEqual([1, 2, 3, 4])
    expect(graph.edges.map((e) => [e.id, e.direction]).sort()).toEqual([
      [10, 'outgoing'],
      [11, 'incoming'],
      [12, 'indirect'],
    ])
  })

  it('keeps root and depth relative to the explorer root after expanding another term', () => {
    // childPage reports term 2 as its own root at depth 0; merge order must not matter.
    const graph = mergeExpansions(
      1,
      new Map([
        [2, childPage],
        [1, rootPage],
      ]),
    )
    expect(graph.nodes.get(1)).toMatchObject({ is_root: true, distance_from_root: 0 })
    expect(graph.nodes.get(2)).toMatchObject({ is_root: false, distance_from_root: 1 })
    expect(graph.nodes.get(4)).toMatchObject({ is_root: false, distance_from_root: 2 })
    expect(childPage.nodes.find((n) => n.id === 2)?.is_root).toBe(true)
  })

  it('counts persisted three-hop chains rather than one hop per response or predicate box', () => {
    const page = createExpansion(
      response(
        4,
        [node(4, 0, true), node(6), node(9), node(11)],
        [edge(1, 4, 6), edge(2, 9, 6), edge(3, 9, 11)],
      ),
    )
    const graph = mergeExpansions(4, new Map([[4, page]]))
    expect([...graph.nodes.values()].map((n) => [n.id, n.distance_from_root])).toEqual([
      [4, 0],
      [6, 1],
      [9, 2],
      [11, 3],
    ])
    expect(buildDisplay(graph, new Map()).nodes).toHaveLength(4)
  })

  it('renders an isolated root as one term without hubs or segments', () => {
    const isolated = createExpansion(response(5, [node(5, 0, true)], []))
    const graph = mergeExpansions(5, new Map([[5, isolated]]))
    expect([...graph.nodes.keys()]).toEqual([5])
    expect(graph.edges).toEqual([])
    const display = buildDisplay(
      graph,
      new Map([
        [5, expansionState(graph.nodes.get(5)!, new Map([[5, isolated]]), new Set(), new Set())],
      ]),
    )
    expect(display.nodes).toMatchObject([
      { termId: 5, isRoot: true, expansion: 'complete', remaining: 0 },
    ])
    expect(display.hubs).toEqual([])
    expect(display.segments).toEqual([])
  })

  it('keeps the root when filters remove every edge', () => {
    const graph = filterGraph(mergeExpansions(1, new Map([[1, rootPage]])), {
      direction: 'both',
      hiddenTypeIds: new Set([1]),
    })
    expect([...graph.nodes.keys()]).toEqual([1])
    expect(graph.edges).toEqual([])
  })

  it('treats expanding a term without further neighbours as harmless', () => {
    const leaf = createExpansion(response(3, [node(3, 0, true), node(1)], [edge(11, 3, 1)]))
    const before = mergeExpansions(1, new Map([[1, rootPage]]))
    const after = mergeExpansions(
      1,
      new Map([
        [1, rootPage],
        [3, leaf],
      ]),
    )
    expect([...after.nodes.keys()].sort()).toEqual([...before.nodes.keys()].sort())
    expect(after.edges.map((e) => e.id)).toEqual(before.edges.map((e) => e.id))
  })

  it('removes terms reachable only through a collapsed term and keeps the root', () => {
    const graph = mergeExpansions(1, new Map([[1, rootPage]]))
    expect(graph.nodes.has(4)).toBe(false)
    expect(graph.nodes.has(1)).toBe(true)
    expect(mergeExpansions(1, new Map()).nodes.size).toBe(0)
    const descendant = createExpansion(response(4, [node(4, 0, true), node(2)], [edge(12, 2, 4)]))
    expect(
      mergeExpansions(
        1,
        new Map([
          [1, rootPage],
          [4, descendant],
        ]),
      ).nodes.has(4),
    ).toBe(false)
  })

  it('reports expansion state', () => {
    const graph = mergeExpansions(1, new Map([[1, rootPage]]))
    const two = graph.nodes.get(2)!
    const none = new Set<number>()
    const map = new Map([[1, rootPage]])
    expect(expansionState(two, map, none, none)).toBe('more')
    expect(expansionState(two, map, new Set([2]), none)).toBe('loading')
    expect(expansionState(two, map, none, new Set([2]))).toBe('failed')
    expect(expansionState(graph.nodes.get(3)!, map, none, none)).toBe('complete')
    const paged = { ...rootPage, nextCursor: 'abc' }
    expect(expansionState(graph.nodes.get(1)!, new Map([[1, paged]]), none, none)).toBe('more')
  })

  it('appends continuation pages without duplicating', () => {
    const page = appendPage(
      rootPage,
      response(1, [node(1, 0, true), node(5)], [edge(10, 1, 2), edge(13, 1, 5)], null),
    )
    expect(page.edges.map((e) => e.id).sort()).toEqual([10, 11, 13])
    expect(page.nextCursor).toBeNull()
  })

  it('filters by direction and type and prunes disconnected terms', () => {
    const graph = mergeExpansions(
      1,
      new Map([
        [1, rootPage],
        [2, childPage],
      ]),
    )
    const outgoing = filterGraph(graph, { direction: 'outgoing', hiddenTypeIds: new Set() })
    expect(outgoing.nodes.has(3)).toBe(false)
    const hidden = filterGraph(graph, { direction: 'both', hiddenTypeIds: new Set([1]) })
    expect(hidden.nodes.size).toBe(1)
    expect(typesInGraph(graph)).toEqual([{ id: 1, label: 'owns', count: 3 }])
  })

  it('aggregates by type id and target, not by label', () => {
    const page = createExpansion(
      response(
        9,
        [node(9, 0, true), node(1), node(2), node(3)],
        [edge(1, 1, 9, 1, 'owns'), edge(2, 2, 9, 1, 'owns'), edge(3, 3, 9, 2, 'owns')],
      ),
    )
    const display = buildDisplay(mergeExpansions(9, new Map([[9, page]])), new Map())
    expect(display.hubs).toHaveLength(1)
    expect(display.hubs[0].relationshipIds).toEqual([1, 2])
    expect(
      display.segments.some((s) => s.relationshipIds[0] === 3 && s.arrow && s.label === 'owns'),
    ).toBe(true)
  })

  it('offers only directly connected glossaries, counted once per assertion and keyed by ID', () => {
    const graph = mergeExpansions(
      1,
      new Map([
        [
          1,
          createExpansion(
            response(
              1,
              [
                node(1, 0, true),
                { ...node(2), glossary_id: 2, glossary_name: 'Non-Life Products' },
                { ...node(3), glossary_id: 3, glossary_name: 'Savings & Banking' },
                { ...node(4), glossary_id: 4, glossary_name: 'Indirect only' },
                { ...node(5), glossary_id: 5, glossary_name: 'Savings & Banking' },
              ],
              [edge(1, 1, 2), edge(2, 1, 2), edge(3, 3, 1), edge(4, 2, 4), edge(5, 5, 1)],
            ),
          ),
        ],
      ]),
    )
    expect(glossariesInGraph(graph)).toEqual([
      { id: 2, label: 'Non-Life Products', count: 2 },
      { id: 3, label: 'Savings & Banking', count: 1 },
      { id: 5, label: 'Savings & Banking', count: 1 },
    ])
    const filtered = filterGraph(graph, {
      direction: 'both',
      hiddenTypeIds: new Set(),
      hiddenGlossaryIds: new Set([2]),
    })
    expect([...filtered.nodes.keys()].sort()).toEqual([1, 3, 5])
    expect(filtered.edges.map((item) => item.id)).toEqual([3, 5])
    expect(glossariesInGraph(graph)).toHaveLength(3)
  })

  it('combines glossary, type and direction filters while preserving an isolated root', () => {
    const graph = mergeExpansions(
      1,
      new Map([
        [
          1,
          createExpansion(
            response(
              1,
              [node(1, 0, true), node(2), { ...node(3), glossary_id: 3 }],
              [edge(1, 1, 2), edge(2, 3, 1, 2)],
            ),
          ),
        ],
      ]),
    )
    expect(glossariesInGraph(graph).map((item) => item.id)).toEqual([1, 3])
    for (const filters of [
      {
        direction: 'outgoing' as const,
        hiddenTypeIds: new Set<number>(),
        hiddenGlossaryIds: new Set([1]),
      },
      { direction: 'both' as const, hiddenTypeIds: new Set([2]), hiddenGlossaryIds: new Set([1]) },
      {
        direction: 'both' as const,
        hiddenTypeIds: new Set<number>(),
        hiddenGlossaryIds: new Set([1, 3]),
      },
    ]) {
      const filtered = filterGraph(graph, filters)
      expect([...filtered.nodes.keys()]).toEqual([1])
      expect(filtered.edges).toEqual([])
    }
    expect(
      glossariesInGraph(
        mergeExpansions(1, new Map([[1, createExpansion(response(1, [node(1, 0, true)], []))]])),
      ),
    ).toEqual([])
  })

  it('preserves unconnected owned terms in glossary mode unless their glossary is hidden', () => {
    const graph = glossaryModel({
      mode: 'glossary_model',
      glossary_id: 1,
      nodes: [
        { ...node(1), belongs_to_selected_glossary: true },
        { ...node(2), belongs_to_selected_glossary: true },
        { ...node(3), glossary_id: 3, is_external_context: true },
      ],
      edges: [edge(1, 1, 3)],
      total_nodes: 3,
      total_edges: 1,
      page_size: 100,
      truncation: { truncated: false, reasons: [], next_cursor: null },
    })
    const filters = {
      direction: 'both' as const,
      hiddenTypeIds: new Set<number>(),
      hiddenGlossaryIds: new Set([3]),
    }
    expect([...filterGraph(graph, filters).nodes.keys()]).toEqual([1, 2])
    expect([
      ...filterGraph(graph, { ...filters, hiddenGlossaryIds: new Set([1]) }).nodes.keys(),
    ]).toEqual([])
  })

  it('keeps self-links out of hubs', () => {
    const page = createExpansion(response(1, [node(1, 0, true)], [edge(1, 1, 1)]))
    const display = buildDisplay(mergeExpansions(1, new Map([[1, page]])), new Map())
    expect(display.hubs).toHaveLength(0)
    expect(display.segments).toHaveLength(1)
  })
})
