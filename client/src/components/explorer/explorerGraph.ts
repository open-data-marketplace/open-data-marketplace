import type { ExplorerGraph, ExplorerNode } from '../../services/dataExplorer'

export const lanes = [
  { id: 'business', label: 'Business Layer' },
  { id: 'logical', label: 'Logical Data Models' },
  { id: 'physical', label: 'Physical Data Assets' },
  { id: 'product', label: 'Consumption' },
] as const
export const summaryTypes = [
  ...lanes.filter((lane) => lane.id !== 'product'),
  { id: 'product', label: 'Data Products' },
  { id: 'use_case', label: 'Use Cases' },
] as const
export function workspaceLane(node: ExplorerNode) {
  // Products and their registered Use Cases share the Consumption band from the original design.
  return node.lane === 'use_case' ? 'product' : node.lane
}
export const relationshipLabels = {
  imported_into: 'Imported into',
  represented_by: 'Represented by',
  implemented_by: 'Implemented by',
  column_of: 'Column of',
  included_in: 'Included in',
  consumed_by: 'Registered consumption',
}
export type ExplorerNodeData = {
  node: ExplorerNode
  dimmed: boolean
  select: () => void
  note?: string
  highlighted?: boolean
  vertical?: boolean
}
export type ExplorerEdgeData = {
  path: string
  label: string
  x: number
  y: number
  dimmed: boolean
  imported?: boolean
}

export function visibleGraph(
  graph: ExplorerGraph,
  visible: ReadonlySet<string>,
  branch = '',
): ExplorerGraph {
  // Hiding a presentation layer never bridges the missing recorded intermediate.
  const nodes = graph.nodes.filter(
    (node) =>
      visible.has(workspaceLane(node)) &&
      (!branch || node.id === graph.root_id || node.branch_ids?.includes(branch)),
  )
  const identities = new Set(nodes.map((node) => node.id))
  return {
    ...graph,
    nodes,
    edges: graph.edges.filter((edge) => identities.has(edge.source) && identities.has(edge.target)),
    counts: Object.fromEntries(
      summaryTypes.map((lane) => [lane.id, nodes.filter((node) => node.lane === lane.id).length]),
    ),
    counts_by_kind: Object.fromEntries(
      [...new Set(nodes.map((node) => node.kind))].map((kind) => [
        kind,
        nodes.filter((node) => node.kind === kind).length,
      ]),
    ),
  }
}

export function mappingCoverage(graph: ExplorerGraph, businessId: string) {
  // Coverage is a recorded business-to-logical-to-physical path, not a compliance assessment.
  const logical = new Set(
    graph.edges
      .filter((edge) => edge.source === businessId && edge.relationship === 'represented_by')
      .map((edge) => edge.target),
  )
  const physical = graph.edges.some(
    (edge) => logical.has(edge.source) && edge.relationship === 'implemented_by',
  )
  return {
    layers: 1 + Number(logical.size > 0) + Number(physical),
    gap: !logical.size ? 'No logical mapping' : !physical ? 'No physical mapping' : '',
  }
}
export function nodeNote(graph: ExplorerGraph, node: ExplorerNode) {
  if (
    node.lane === 'business' &&
    (node.is_imported || !graph.edges.some((edge) => edge.relationship === 'imported_into'))
  ) {
    const coverage = mappingCoverage(graph, node.id)
    return `Mapping coverage ${coverage.layers}/3 layers${coverage.gap ? ` · ${coverage.gap}` : ''}`
  }
  if (
    node.lane === 'logical' &&
    !graph.edges.some((edge) => edge.source === node.id && edge.relationship === 'implemented_by')
  )
    return 'No physical mapping'
  return ''
}
export function kindLabel(node: Pick<ExplorerNode, 'kind'>) {
  // Preserve the actual physical kind while making catalogue discriminators readable.
  return node.kind
    .split('_')
    .map((word) => word.charAt(0).toUpperCase() + word.slice(1))
    .join(' ')
}

export function alignSemanticRanks(
  nodes: ExplorerNode[],
  edges: ExplorerGraph['edges'],
  positions: Map<string, ElkNode>,
  depth: (node: ExplorerNode) => number,
) {
  // ELK label ranks may differ within one semantic layer; retain clearance when aligning them.
  const incoming = new Map<string, number>()
  for (const edge of edges) incoming.set(edge.target, (incoming.get(edge.target) ?? 0) + 1)
  let nextY = 16
  for (const rank of [...new Set(nodes.map(depth))].sort((a, b) => a - b)) {
    const level = nodes
      .filter((node) => depth(node) === rank)
      .map((node) => positions.get(node.id)!)
      .sort((a, b) => (a.x ?? 0) - (b.x ?? 0))
    let right = 194
    for (const item of level) {
      item.y = nextY
      const shift = Math.max(0, right - (item.x ?? 0))
      if (shift) {
        const moved = new Set([item.id])
        const queue = [item.id]
        // Move exclusive implementations with their branch, but let shared convergence keep ELK's position.
        for (let index = 0; index < queue.length; index++) {
          const current = positions.get(queue[index])!
          current.x = (current.x ?? 0) + shift
          for (const edge of edges) {
            if (
              edge.source !== current.id ||
              incoming.get(edge.target) !== 1 ||
              moved.has(edge.target)
            )
              continue
            moved.add(edge.target)
            queue.push(edge.target)
          }
        }
      }
      right = (item.x ?? 0) + (item.width ?? 280) + 40
    }
    nextY += Math.max(...level.map((item) => item.height ?? 100)) + 52
  }
  return nextY
}

export function lineageEdgeRoute(
  edge: ExplorerGraph['edges'][number],
  label: string,
  positions: Map<string, ElkNode>,
) {
  const source = positions.get(edge.source)!
  const target = positions.get(edge.target)!
  const start = {
    x: (source.x ?? 0) + (source.width ?? 280) / 2,
    y: (source.y ?? 0) + (source.height ?? 100),
  }
  const end = { x: (target.x ?? 0) + (target.width ?? 280) / 2, y: target.y ?? 0 }
  const middle = (start.y + end.y) / 2
  let x = (start.x + end.x) / 2
  let points = [start, { x: start.x, y: middle }, { x: end.x, y: middle }, end]
  const boxes = [...positions.values()]
  // A native implementation may skip the imported row; neither its route nor label may cover a card.
  const blocked = boxes
    .filter((node) => node.id !== edge.source && node.id !== edge.target)
    .some((node) => {
      const left = node.x ?? 0,
        right = left + (node.width ?? 280)
      const top = node.y ?? 0,
        bottom = top + (node.height ?? 100)
      return (
        (label.length > 0 &&
          x + label.length * 3 + 8 > left &&
          x - label.length * 3 - 8 < right &&
          middle + 10 > top &&
          middle - 10 < bottom) ||
        points.slice(1).some((point, index) => {
          const previous = points[index]
          return (
            Math.max(point.x, previous.x) > left &&
            Math.min(point.x, previous.x) < right &&
            Math.max(point.y, previous.y) > top &&
            Math.min(point.y, previous.y) < bottom
          )
        })
      )
    })
  if (blocked) {
    x = Math.min(...boxes.map((node) => node.x ?? 0)) - Math.max(80, label.length * 3 + 20)
    const above =
      Math.max(
        ...boxes
          .filter((node) => node.y === source.y)
          .map((node) => (node.y ?? 0) + (node.height ?? 100)),
      ) + 13
    points = [
      start,
      { x: start.x, y: above },
      { x, y: above },
      { x, y: end.y - 13 },
      { x: end.x, y: end.y - 13 },
      end,
    ]
  }
  return { points, x, y: middle }
}
export function pathsTo(graph: ExplorerGraph, selected: string) {
  // Highlight directed evidence between the starting subject and selection in either direction.
  function reach(start: string, reverse: boolean) {
    const visited = new Set([start]),
      queue = [start]
    for (let i = 0; i < queue.length; i++)
      for (const edge of graph.edges) {
        const from = reverse ? edge.target : edge.source,
          to = reverse ? edge.source : edge.target
        if (from === queue[i] && !visited.has(to)) {
          visited.add(to)
          queue.push(to)
        }
      }
    return visited
  }
  const start = reach(graph.root_id, false).has(selected) ? graph.root_id : selected
  const end = start === graph.root_id ? selected : graph.root_id
  const ancestors = reach(end, true),
    descendants = reach(start, false)
  const nodes = new Set([selected]),
    edges = new Set<string>()
  for (const edge of graph.edges) {
    if (
      ancestors.has(edge.target) &&
      (selected === graph.root_id || descendants.has(edge.source))
    ) {
      nodes.add(edge.source)
      nodes.add(edge.target)
      edges.add(edge.id)
    }
  }
  return { nodes, edges }
}
export function connectionPaths(graph: ExplorerGraph, selected: string) {
  // Show distinct evidence paths without duplicating a convergent Data Product card.
  const byId = new Map(graph.nodes.map((node) => [node.id, node]))
  const paths: { names: string; evidence: string[] }[] = []
  function walk(id: string, stop: string, trail: string[], evidence: string[]) {
    // The graph is bounded; a cycle guard protects rendering from malformed adapters.
    if (trail.includes(id) || paths.length >= (graph.edge_limit ?? 400)) return
    const next = [id, ...trail]
    if (id === stop) {
      paths.push({
        names: next
          .map((key) =>
            (() => {
              const node = byId.get(key)
              return node?.lane === 'product' && node.version
                ? `${node.name} (${node.version})`
                : (node?.name ?? key)
            })(),
          )
          .join(' → '),
        evidence,
      })
      return
    }
    for (const edge of graph.edges.filter((edge) => edge.target === id)) {
      walk(edge.source, stop, next, [edge.evidence, ...evidence])
    }
  }
  walk(selected, graph.root_id, [], [])
  // Product roots sit after their Assets and semantic mappings; evidence direction stays unchanged.
  if (!paths.length) walk(graph.root_id, selected, [], [])
  return paths
}
import type { ElkNode } from 'elkjs/lib/elk-api.js'
