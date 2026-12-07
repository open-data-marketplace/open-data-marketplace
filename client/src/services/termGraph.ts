import { request } from './auth'
import type { TermGraph } from './generated/term_graph'
import type { GraphNode as CanonicalGraphNode } from './generated/graph_node'
import type { GraphEdge as CanonicalGraphEdge } from './generated/graph_edge'
import type { GlossaryGraphResponse } from './generated/glossary_graph_response'

export type { GraphEdge as CanonicalGraphEdge } from './generated/graph_edge'
export type { GraphNode as CanonicalGraphNode } from './generated/graph_node'
export type { TermGraph } from './generated/term_graph'

// The explorer always requests both directions; direction and type filters are
// applied to the loaded canonical graph so that expansion counts stay consistent.
export const getTermGraph = (
  termId: number,
  cursor?: string | null,
  signal?: AbortSignal,
  depth = 3,
) => {
  const query = new URLSearchParams({ depth: String(depth), direction: 'both' })
  if (cursor) query.set('cursor', cursor)
  return request<TermGraph>(
    `/business-terms/${termId}/graph?${query}`,
    'GET',
    undefined,
    undefined,
    signal,
  )
}

export type { GlossaryGraphResponse as GlossaryGraph } from './generated/glossary_graph_response'

export const getGlossaryGraph = (
  glossaryId: number,
  cursor?: string | null,
  signal?: AbortSignal,
) => {
  const query = new URLSearchParams()
  if (cursor) query.set('cursor', cursor)
  return request<GlossaryGraphResponse>(
    `/glossaries/${glossaryId}/graph?${query}`,
    'GET',
    undefined,
    undefined,
    signal,
  )
}

export type GraphResponse = TermGraph | GlossaryGraphResponse

/** Accumulate canonical pages without rebuilding the simulation on each page. */
export async function loadCompleteGraph(
  scope: { mode: 'glossary_model' | 'term_neighborhood'; id: number },
  signal: AbortSignal,
  onProgress: (nodes: number, edges: number) => void,
): Promise<GraphResponse> {
  const nodes = new Map<number, CanonicalGraphNode>()
  const edges = new Map<number, CanonicalGraphEdge>()
  const cursors = new Set<string>()
  const totals = new Map<number, number>()
  let cursor: string | null = null
  while (true) {
    const page: GraphResponse =
      scope.mode === 'glossary_model'
        ? await getGlossaryGraph(scope.id, cursor, signal)
        : await getTermGraph(scope.id, cursor, signal)
    signal.throwIfAborted()
    if (
      'glossary_id' in page
        ? scope.mode !== 'glossary_model' || page.glossary_id !== scope.id
        : scope.mode !== 'term_neighborhood' || page.root_id !== scope.id
    ) {
      throw new Error('Graph response does not match the requested scope')
    }
    const pageCounts = new Map<number, number>()
    for (const edge of page.edges) {
      for (const endpoint of new Set([edge.source_term_id, edge.target_term_id])) {
        pageCounts.set(endpoint, (pageCounts.get(endpoint) ?? 0) + 1)
      }
    }
    if (page.mode === 'term_neighborhood') {
      for (const node of page.nodes)
        totals.set(node.id, node.more_neighbors + (pageCounts.get(node.id) ?? 0))
    }
    page.nodes.forEach((node) => nodes.set(node.id, node))
    page.edges.forEach((edge) => edges.set(edge.id, edge))
    onProgress(nodes.size, edges.size)
    cursor = page.truncation.next_cursor
    if (!cursor) {
      if (
        page.truncation.truncated ||
        [...edges.values()].some(
          (edge) => !nodes.has(edge.source_term_id) || !nodes.has(edge.target_term_id),
        )
      ) {
        throw new Error('Incomplete graph response')
      }
      if (
        'glossary_id' in page &&
        (nodes.size !== page.total_nodes || edges.size !== page.total_edges)
      ) {
        throw new Error('Graph changed while loading; retry to retrieve a complete graph')
      }
      const loadedCounts = new Map<number, number>()
      for (const edge of edges.values()) {
        for (const endpoint of new Set([edge.source_term_id, edge.target_term_id])) {
          loadedCounts.set(endpoint, (loadedCounts.get(endpoint) ?? 0) + 1)
        }
      }
      return {
        ...page,
        nodes: [...nodes.values()].map((node) => ({
          ...node,
          more_neighbors: Math.max(
            0,
            (totals.get(node.id) ?? 0) - (loadedCounts.get(node.id) ?? 0),
          ),
        })),
        edges: [...edges.values()],
      }
    }
    if (cursors.has(cursor)) throw new Error('Graph pagination did not progress')
    cursors.add(cursor)
  }
}
