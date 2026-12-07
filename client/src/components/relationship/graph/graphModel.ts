import type {
  CanonicalGraphEdge,
  CanonicalGraphNode,
  GlossaryGraph,
  TermGraph,
} from '../../../services/termGraph'

export type ExpansionState = 'more' | 'complete' | 'loading' | 'failed'
export type DirectionFilter = 'both' | 'outgoing' | 'incoming'

export type { CanonicalGraphEdge, CanonicalGraphNode }

/** Canonical response data for one expanded term, merged across continuation pages. */
export interface Expansion {
  nodeId: number
  nodes: CanonicalGraphNode[]
  edges: CanonicalGraphEdge[]
  nextCursor: string | null
  // Authorized incident assertions per term, as known when the page was loaded.
  totals: Map<number, number>
}

export interface ExplorerNode extends CanonicalGraphNode {
  totalIncident: number
  knownIncident: number
}

export interface CanonicalGraph {
  rootId: number | null
  mode: 'term_neighborhood' | 'glossary_model'
  nodes: Map<number, ExplorerNode>
  edges: CanonicalGraphEdge[]
}

export interface GraphFilters {
  direction: DirectionFilter
  hiddenTypeIds: ReadonlySet<number>
  hiddenGlossaryIds?: ReadonlySet<number>
}

export interface DisplayNode {
  key: string
  kind: 'term'
  termId: number
  conceptKind: NonNullable<CanonicalGraphNode['kind']>
  label: string
  glossaryName: string
  isRoot: boolean
  isExternalContext: boolean
  expansion: ExpansionState
  remaining: number
}

/** A derived hub shared by incoming assertions with the same type and target. */
export interface PredicateHub {
  key: string
  kind: 'hub'
  typeId: number
  targetTermId: number
  label: string
  relationshipIds: number[]
}

/** A derived drawing segment; it is never a canonical relationship. */
export interface DisplaySegment {
  key: string
  sourceKey: string
  targetKey: string
  relationshipIds: number[]
  typeId: number
  label: string | null
  arrow: boolean
  criticality?: boolean
}

export interface GraphDisplay {
  nodes: DisplayNode[]
  hubs: PredicateHub[]
  segments: DisplaySegment[]
}

export const termKey = (termId: number) => `term:${termId}`

function responseTotals(response: TermGraph): Map<number, number> {
  const counts = new Map<number, number>()
  for (const edge of response.edges) {
    for (const endpoint of new Set([edge.source_term_id, edge.target_term_id])) {
      counts.set(endpoint, (counts.get(endpoint) ?? 0) + 1)
    }
  }
  const totals = new Map<number, number>()
  for (const node of response.nodes) {
    totals.set(node.id, node.more_neighbors + (counts.get(node.id) ?? 0))
  }
  return totals
}

export function createExpansion(response: TermGraph): Expansion {
  return {
    nodeId: response.root_id,
    nodes: [...response.nodes],
    edges: [...response.edges],
    nextCursor: response.truncation.next_cursor,
    totals: responseTotals(response),
  }
}

export function appendPage(expansion: Expansion, response: TermGraph): Expansion {
  const nodes = new Map(expansion.nodes.map((node) => [node.id, node]))
  response.nodes.forEach((node) => nodes.set(node.id, node))
  const edges = new Map(expansion.edges.map((edge) => [edge.id, edge]))
  response.edges.forEach((edge) => edges.set(edge.id, edge))
  const totals = new Map(expansion.totals)
  responseTotals(response).forEach((total, id) => totals.set(id, total))
  return {
    nodeId: expansion.nodeId,
    nodes: [...nodes.values()],
    edges: [...edges.values()],
    nextCursor: response.truncation.next_cursor,
    totals,
  }
}

const relativeDirection = (
  edge: CanonicalGraphEdge,
  rootId: number,
): CanonicalGraphEdge['direction'] =>
  edge.source_term_id === rootId
    ? 'outgoing'
    : edge.target_term_id === rootId
      ? 'incoming'
      : 'indirect'

/**
 * Merges the expansions reachable from the root. Collapsing a term removes its
 * expansion, which also drops terms that were only reachable through it. The root
 * is always kept.
 */
export function mergeExpansions(
  rootId: number,
  expansions: ReadonlyMap<number, Expansion>,
): CanonicalGraph {
  const known = new Map<number, ExplorerNode>()
  const totals = new Map<number, number>()
  const candidates = new Map<number, CanonicalGraphEdge>()
  const available = new Set([rootId])
  const expansionQueue = [rootId]
  // Activate only expansions connected through the loaded scope. Collapsing an
  // intermediate expansion must not leave a child's cached expansion connected.
  for (let index = 0; index < expansionQueue.length; index++) {
    const expansion = expansions.get(expansionQueue[index])
    if (!expansion) continue
    for (const node of expansion.nodes)
      known.set(node.id, { ...node, totalIncident: 0, knownIncident: 0 })
    expansion.totals.forEach((total, id) => totals.set(id, total))
    for (const edge of expansion.edges) candidates.set(edge.id, edge)
    for (const node of expansion.nodes) {
      if (!available.has(node.id)) {
        available.add(node.id)
        expansionQueue.push(node.id)
      }
    }
  }
  const adjacency = new Map<number, CanonicalGraphEdge[]>()
  for (const edge of candidates.values()) {
    for (const endpoint of new Set([edge.source_term_id, edge.target_term_id])) {
      const incident = adjacency.get(endpoint) ?? []
      incident.push(edge)
      adjacency.set(endpoint, incident)
    }
  }
  // Count canonical assertions, not predicate boxes or expansion responses.
  const depths = new Map<number, number>([[rootId, 0]])
  const edges = new Map<number, CanonicalGraphEdge>()
  const queue = [rootId]
  for (let index = 0; index < queue.length; index++) {
    const current = queue[index]
    for (const edge of adjacency.get(current) ?? []) {
      edges.set(edge.id, { ...edge, direction: relativeDirection(edge, rootId) })
      for (const endpoint of [edge.source_term_id, edge.target_term_id]) {
        if (!depths.has(endpoint) && known.has(endpoint)) {
          depths.set(endpoint, (depths.get(current) ?? 0) + 1)
          queue.push(endpoint)
        }
      }
    }
  }

  const nodes = new Map<number, ExplorerNode>()
  for (const [id, depth] of depths) {
    const node = known.get(id)
    if (node) nodes.set(id, { ...node, distance_from_root: depth, is_root: id === rootId })
  }
  const visibleEdges = [...edges.values()]
    .filter((edge) => nodes.has(edge.source_term_id) && nodes.has(edge.target_term_id))
    .sort((a, b) => a.id - b.id)
  const counts = new Map<number, number>()
  for (const edge of visibleEdges) {
    for (const endpoint of new Set([edge.source_term_id, edge.target_term_id])) {
      counts.set(endpoint, (counts.get(endpoint) ?? 0) + 1)
    }
  }
  for (const node of nodes.values()) {
    node.knownIncident = counts.get(node.id) ?? 0
    node.totalIncident = Math.max(totals.get(node.id) ?? 0, node.knownIncident)
  }
  return { rootId, mode: 'term_neighborhood', nodes, edges: visibleEdges }
}

export function glossaryModel(response: GlossaryGraph | null): CanonicalGraph {
  const edges = response?.edges ?? []
  const nodes = new Map<number, ExplorerNode>()
  const counts = new Map<number, number>()
  for (const edge of edges) {
    for (const endpoint of new Set([edge.source_term_id, edge.target_term_id])) {
      counts.set(endpoint, (counts.get(endpoint) ?? 0) + 1)
    }
  }
  for (const node of response?.nodes ?? []) {
    const count = counts.get(node.id) ?? 0
    nodes.set(node.id, { ...node, totalIncident: count, knownIncident: count })
  }
  return { rootId: null, mode: 'glossary_model', nodes, edges }
}

export function expansionState(
  node: ExplorerNode,
  expansions: ReadonlyMap<number, Expansion>,
  loading: ReadonlySet<number>,
  failed: ReadonlySet<number>,
): ExpansionState {
  if (loading.has(node.id)) return 'loading'
  if (failed.has(node.id)) return 'failed'
  if (expansions.get(node.id)?.nextCursor) return 'more'
  return node.totalIncident > node.knownIncident ? 'more' : 'complete'
}

/** Applies the display filters, then drops anything no longer connected to the root. */
export function filterGraph(graph: CanonicalGraph, filters: GraphFilters): CanonicalGraph {
  // Keep the starting term as context, but hide other terms from unchecked glossaries.
  const included = (id: number) =>
    id === graph.rootId || !filters.hiddenGlossaryIds?.has(graph.nodes.get(id)!.glossary_id)
  const edges = graph.edges.filter(
    (edge) =>
      included(edge.source_term_id) &&
      included(edge.target_term_id) &&
      !filters.hiddenTypeIds.has(edge.relationship_type_id) &&
      (filters.direction === 'both' ||
        edge.direction === 'indirect' ||
        edge.direction === filters.direction),
  )
  const reachable = new Set<number>(graph.rootId === null ? [] : [graph.rootId])
  if (graph.mode === 'glossary_model') {
    for (const node of graph.nodes.values()) {
      if (node.belongs_to_selected_glossary && included(node.id)) reachable.add(node.id)
    }
    for (const edge of edges) {
      reachable.add(edge.source_term_id)
      reachable.add(edge.target_term_id)
    }
  }
  let grew = true
  while (grew) {
    grew = false
    for (const edge of edges) {
      const a = reachable.has(edge.source_term_id)
      const b = reachable.has(edge.target_term_id)
      if (a !== b) {
        reachable.add(a ? edge.target_term_id : edge.source_term_id)
        grew = true
      }
    }
  }
  const nodes = new Map([...graph.nodes].filter(([id]) => reachable.has(id)))
  return {
    rootId: graph.rootId,
    mode: graph.mode,
    nodes,
    edges: edges.filter((edge) => nodes.has(edge.source_term_id) && nodes.has(edge.target_term_id)),
  }
}

/**
 * Builds the drawing structures. Incoming assertions that share a type and target
 * (type_id + target_id, never the label) are routed through one predicate hub.
 */
export function buildDisplay(
  graph: CanonicalGraph,
  states: ReadonlyMap<number, ExpansionState>,
): GraphDisplay {
  const nodes: DisplayNode[] = [...graph.nodes.values()]
    .sort((a, b) =>
      a.id === graph.rootId
        ? -1
        : b.id === graph.rootId
          ? 1
          : (a.distance_from_root ?? 0) - (b.distance_from_root ?? 0) || a.id - b.id,
    )
    .map((node) => ({
      key: termKey(node.id),
      kind: 'term',
      termId: node.id,
      // Older graph responses omit kind and retain the standard Business Term appearance.
      conceptKind: node.kind ?? 'business_term',
      label: node.name,
      glossaryName: node.glossary_name,
      isRoot: node.id === graph.rootId,
      isExternalContext: node.is_external_context ?? false,
      expansion: states.get(node.id) ?? 'complete',
      remaining: Math.max(0, node.totalIncident - node.knownIncident),
    }))

  const criticalGroups = new Set<string>()
  const groups = new Map<string, CanonicalGraphEdge[]>()
  for (const edge of graph.edges) {
    if (edge.source_term_id === edge.target_term_id) continue
    const key = `${edge.relationship_type_id}:${edge.target_term_id}`
    const group = groups.get(key) ?? []
    group.push(edge)
    groups.set(key, group)
    if (edge.is_critical) criticalGroups.add(key)
  }

  const hubs: PredicateHub[] = []
  const segments: DisplaySegment[] = []
  const hubbed = new Set<number>()
  for (const [group, members] of groups) {
    // A critical assertion needs its own arrow all the way to its target.
    if (members.length < 2 || criticalGroups.has(group)) continue
    const first = members[0]
    const hubKey = `hub:${group}`
    hubs.push({
      key: hubKey,
      kind: 'hub',
      typeId: first.relationship_type_id,
      targetTermId: first.target_term_id,
      label: first.type_label,
      relationshipIds: members.map((edge) => edge.id),
    })
    for (const edge of members) {
      hubbed.add(edge.id)
      segments.push({
        key: `segment:${edge.id}:in`,
        sourceKey: termKey(edge.source_term_id),
        targetKey: hubKey,
        relationshipIds: [edge.id],
        typeId: edge.relationship_type_id,
        label: null,
        arrow: false,
      })
    }
    segments.push({
      key: `segment:${hubKey}:out`,
      sourceKey: hubKey,
      targetKey: termKey(first.target_term_id),
      relationshipIds: members.map((edge) => edge.id),
      typeId: first.relationship_type_id,
      label: null,
      arrow: true,
    })
  }
  for (const edge of graph.edges) {
    if (hubbed.has(edge.id)) continue
    segments.push({
      key: `segment:${edge.id}`,
      sourceKey: termKey(edge.source_term_id),
      targetKey: termKey(edge.target_term_id),
      relationshipIds: [edge.id],
      typeId: edge.relationship_type_id,
      label: edge.type_label,
      arrow: true,
      criticality: edge.is_critical
        ? true
        : criticalGroups.has(`${edge.relationship_type_id}:${edge.target_term_id}`)
          ? false
          : undefined,
    })
  }
  return { nodes, hubs, segments }
}

/** Types present in the loaded graph, for the filter panel. */
export function typesInGraph(
  graph: CanonicalGraph,
): Array<{ id: number; label: string; count: number }> {
  const types = new Map<number, { id: number; label: string; count: number }>()
  for (const edge of graph.edges) {
    const entry = types.get(edge.relationship_type_id) ?? {
      id: edge.relationship_type_id,
      label: edge.type_label,
      count: 0,
    }
    entry.count += 1
    types.set(edge.relationship_type_id, entry)
  }
  return [...types.values()].sort((a, b) => a.label.localeCompare(b.label) || a.id - b.id)
}

/** Only direct incoming/outgoing counterparts supply glossary filter options. */
export function glossariesInGraph(
  graph: CanonicalGraph,
): Array<{ id: number; label: string; count: number }> {
  const glossaries = new Map<number, { id: number; label: string; count: number }>()
  for (const edge of graph.edges) {
    const counterparts =
      graph.rootId === null
        ? [edge.source_term_id, edge.target_term_id]
        : edge.source_term_id === graph.rootId
          ? [edge.target_term_id]
          : edge.target_term_id === graph.rootId
            ? [edge.source_term_id]
            : []
    const counted = new Set<number>()
    for (const id of counterparts) {
      const node = graph.nodes.get(id)!
      if (counted.has(node.glossary_id)) continue
      counted.add(node.glossary_id)
      const entry = glossaries.get(node.glossary_id) ?? {
        id: node.glossary_id,
        label: node.glossary_name,
        count: 0,
      }
      entry.count += 1
      glossaries.set(entry.id, entry)
    }
  }
  return [...glossaries.values()].sort((a, b) => a.label.localeCompare(b.label) || a.id - b.id)
}
