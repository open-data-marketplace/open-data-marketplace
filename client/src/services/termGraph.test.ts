import { afterEach, describe, expect, it, vi } from 'vitest'
import {
  loadCompleteGraph,
  type CanonicalGraphNode,
  type GlossaryGraph,
  type TermGraph,
} from './termGraph'

const node = (id: number, owned = true): CanonicalGraphNode => ({
  id,
  name: `T${id}`,
  definition_preview: '',
  glossary_id: owned ? 1 : 2,
  glossary_name: owned ? 'G' : 'External',
  published_revision_id: id,
  distance_from_root: null,
  is_root: false,
  more_neighbors: 0,
  belongs_to_selected_glossary: owned,
  is_external_context: !owned,
})
const edge = {
  id: 10,
  source_term_id: 2,
  target_term_id: 3,
  relationship_type_id: 1,
  type_key: 'related',
  type_label: 'Related',
  type_inverse_label: null,
  owning_glossary_id: 1,
  direction: 'outgoing' as const,
}
const page = (
  nodes: CanonicalGraphNode[],
  next: string | null,
  edges: GlossaryGraph['edges'] = [],
): GlossaryGraph => ({
  mode: 'glossary_model',
  glossary_id: 1,
  root_id: null,
  nodes,
  edges,
  total_nodes: 3,
  total_edges: 1,
  page_size: 1,
  truncation: { truncated: next !== null, reasons: next ? ['node_limit'] : [], next_cursor: next },
})
const json = (body: unknown, status = 200) =>
  new Response(JSON.stringify(body), {
    status,
    headers: { 'Content-Type': 'application/json' },
  })
afterEach(() => vi.unstubAllGlobals())

describe('complete graph loading', () => {
  it('retrieves every glossary page, preserving isolated terms and deduplicating canonical ids', async () => {
    const responses = [
      page([node(1)], 'two'),
      page([node(2)], 'edges'),
      page([node(2), node(3, false)], null, [edge]),
    ]
    const fetchMock = vi.fn().mockImplementation(async () => json(responses.shift()))
    vi.stubGlobal('fetch', fetchMock)
    const progress = vi.fn()
    const controller = new AbortController()
    const result = await loadCompleteGraph(
      { mode: 'glossary_model', id: 1 },
      controller.signal,
      progress,
    )
    expect(result.nodes.map((n) => n.id)).toEqual([1, 2, 3])
    expect(result.edges).toEqual([edge])
    expect(fetchMock).toHaveBeenCalledTimes(3)
    expect(fetchMock.mock.calls.map(([url]) => url)).toEqual([
      '/api/glossaries/1/graph?',
      '/api/glossaries/1/graph?cursor=two',
      '/api/glossaries/1/graph?cursor=edges',
    ])
    expect(progress.mock.calls).toEqual([
      [1, 0],
      [2, 0],
      [3, 1],
    ])
    expect(fetchMock.mock.calls[0]?.[1].signal).toBe(controller.signal)
  })

  it.each([404, 503])(
    'rejects a failed continuation (%s) rather than returning a success-shaped partial graph',
    async (status) => {
      vi.stubGlobal(
        'fetch',
        vi
          .fn()
          .mockResolvedValueOnce(json(page([node(1)], 'next')))
          .mockResolvedValueOnce(json({ detail: 'Page failed' }, status)),
      )
      await expect(
        loadCompleteGraph({ mode: 'glossary_model', id: 1 }, new AbortController().signal, vi.fn()),
      ).rejects.toThrow('Page failed')
    },
  )

  it('detects mismatched totals, repeated cursors and missing endpoints', async () => {
    for (const responses of [
      [page([node(1)], null)],
      [page([node(1)], 'loop'), page([node(1)], 'loop')],
      [{ ...page([node(1), node(2)], null, [edge]), total_nodes: 2 }],
    ]) {
      vi.stubGlobal(
        'fetch',
        vi.fn(async () => json(responses.shift())),
      )
      await expect(
        loadCompleteGraph({ mode: 'glossary_model', id: 1 }, new AbortController().signal, vi.fn()),
      ).rejects.toThrow()
    }
  })

  it('requests three term hops explicitly and normalizes incident totals across pages', async () => {
    const root = { ...node(2), is_root: true, distance_from_root: 0, more_neighbors: 1 }
    const termPage: TermGraph = {
      mode: 'term_neighborhood',
      root_id: 2,
      nodes: [root, { ...node(3), distance_from_root: 1 }],
      edges: [edge],
      limits: {
        depth: 3,
        node_limit: 100,
        edge_limit: 1,
        direction: 'both',
        relationship_type_ids: [],
      },
      truncation: { truncated: true, reasons: ['edge_limit'], next_cursor: 'next' },
    }
    const second = {
      ...termPage,
      nodes: [root, node(4)],
      edges: [{ ...edge, id: 11, target_term_id: 4 }],
      truncation: { truncated: false, reasons: [], next_cursor: null },
    }
    const fetchMock = vi
      .fn()
      .mockResolvedValueOnce(json(termPage))
      .mockResolvedValueOnce(json(second))
    vi.stubGlobal('fetch', fetchMock)
    const result = await loadCompleteGraph(
      { mode: 'term_neighborhood', id: 2 },
      new AbortController().signal,
      vi.fn(),
    )
    expect(fetchMock.mock.calls[0]?.[0]).toContain('/business-terms/2/graph?depth=3&direction=both')
    expect(result.nodes.find((n) => n.id === 2)?.more_neighbors).toBe(0)
    expect(result.nodes).toHaveLength(3)
  })
})
