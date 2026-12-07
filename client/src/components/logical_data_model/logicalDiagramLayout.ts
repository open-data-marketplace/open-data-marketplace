import type { ElkNode } from 'elkjs/lib/elk-api'
import type {
  DiagramEdge,
  DiagramGeometry,
  DiagramGraph,
  DiagramPoint,
} from './logicalDiagramGraph'
import { cardinalityLabel } from './logicalDiagramGraph'

export async function layoutLogicalDiagram(
  elk: { layout: (graph: ElkNode) => Promise<ElkNode> },
  graph: DiagramGraph,
  measurements: Map<string, DiagramGeometry>,
): Promise<DiagramGraph> {
  const input: ElkNode = {
    id: 'logical-model',
    layoutOptions: {
      'elk.algorithm': 'layered',
      'elk.direction': 'RIGHT',
      'elk.edgeRouting': 'ORTHOGONAL',
      'elk.spacing.nodeNode': '64',
      'elk.layered.spacing.nodeNodeBetweenLayers': String(
        Math.max(
          96,
          ...graph.edges.map((edge) => Math.min(220, edge.data.relationship.label.length * 7 + 40)),
        ),
      ),
      'elk.spacing.edgeNode': '32',
      'elk.spacing.edgeEdge': '20',
      'elk.layered.considerModelOrder.strategy': 'NODES_AND_EDGES',
      'elk.layered.nodePlacement.strategy': 'BRANDES_KOEPF',
      'elk.layered.mergeEdges': 'false',
    },
    children: graph.nodes.map((node) => {
      const geometry = measurements.get(node.id)
      if (!geometry) throw new Error('An Entity could not be measured for diagram layout.')
      return {
        id: node.id,
        width: geometry.width,
        height: geometry.height,
        layoutOptions: { 'elk.portConstraints': 'FIXED_POS' },
        ports: geometry.ports.map((port) => ({
          id: `${node.id}/${port.id}`,
          x: port.x,
          y: port.y,
          width: 0,
          height: 0,
          layoutOptions: { 'elk.port.side': port.side === 'right' ? 'EAST' : 'WEST' },
        })),
      }
    }),
    edges: graph.edges.map((edge) => ({
      id: edge.id,
      sources: [`${edge.source}/${edge.sourceHandle}`],
      targets: [`${edge.target}/${edge.targetHandle}`],
    })),
  }
  const result = await elk.layout(input)
  const positions = new Map(
    result.children?.map((node) => {
      if (node.x === undefined || node.y === undefined)
        throw new Error('Diagram layout did not return an Entity position.')
      return [node.id, { x: node.x, y: node.y }]
    }),
  )
  const routes = new Map(
    result.edges?.map((edge) => {
      const section = edge.sections?.[0]
      if (!section) throw new Error('Diagram layout did not return a relationship route.')
      return [edge.id, [section.startPoint, ...(section.bendPoints ?? []), section.endPoint]]
    }),
  )
  const laidOut = {
    nodes: graph.nodes.map((node) => {
      const position = positions.get(node.id)
      if (!position) throw new Error('Diagram layout omitted an Entity.')
      return { ...node, position }
    }),
    edges: graph.edges.map((edge) => {
      const points = routes.get(edge.id)
      if (!points) throw new Error('Diagram layout omitted a relationship.')
      return { ...edge, data: { ...edge.data, points } }
    }),
  }
  const endpoints = new Map<string, string[]>()
  for (const edge of laidOut.edges) {
    const key = `${edge.source}/${edge.sourceHandle}/${edge.target}/${edge.targetHandle}`
    endpoints.set(key, [...(endpoints.get(key) ?? []), edge.id])
  }
  const parallelIds = new Set([...endpoints.values()].filter((ids) => ids.length > 1).flat())
  return parallelIds.size
    ? routeDraggedDiagram(laidOut, measurements, parallelIds)
    : placeDiagramLabels(laidOut, measurements)
}

function placeDiagramLabels(
  graph: DiagramGraph,
  measurements: Map<string, DiagramGeometry>,
): DiagramGraph {
  const occupied: Obstacle[] = graph.nodes.map((node) => {
    const geometry = measurements.get(node.id)
    if (!geometry) throw new Error('Entity measurements are missing for relationship labels.')
    return {
      left: node.position.x - 8,
      right: node.position.x + geometry.width + 8,
      top: node.position.y - 8,
      bottom: node.position.y + geometry.height + 8,
    }
  })
  for (const edge of graph.edges) {
    for (const [point, offset, cardinality] of [
      [edge.data.points[0], 22, edge.data.relationship.source_cardinality],
      [
        edge.data.points[edge.data.points.length - 1],
        -22,
        edge.data.relationship.target_cardinality,
      ],
    ] as const) {
      const label = cardinalityLabel(cardinality)
      if (point && label) {
        const halfWidth = (label.length * 7 + 12) / 2
        occupied.push({
          left: point.x + offset - halfWidth,
          right: point.x + offset + halfWidth,
          top: point.y - 12,
          bottom: point.y + 12,
        })
      }
    }
  }
  return {
    nodes: graph.nodes,
    edges: graph.edges.map((edge) => {
      if (!edge.data.showLabel || !edge.data.relationship.label) return edge
      const halfWidth = Math.min(224, edge.data.relationship.label.length * 7 + 20) / 2
      const segments = edge.data.points
        .slice(1)
        .map((point, index) => {
          const before = edge.data.points[index]
          return { before, point, length: Math.hypot(point.x - before.x, point.y - before.y) }
        })
        .sort((a, b) => b.length - a.length)
      const labelBox = (position: DiagramPoint): Obstacle => ({
        left: position.x - halfWidth,
        right: position.x + halfWidth,
        top: position.y - 12,
        bottom: position.y + 12,
      })
      const overlaps = (box: Obstacle) =>
        occupied.some(
          (item) =>
            box.left < item.right &&
            box.right > item.left &&
            box.top < item.bottom &&
            box.bottom > item.top,
        )
      for (const segment of segments) {
        for (const fraction of [0.5, 0.25, 0.75]) {
          const center = {
            x: segment.before.x + (segment.point.x - segment.before.x) * fraction,
            y: segment.before.y + (segment.point.y - segment.before.y) * fraction,
          }
          for (const offset of [0, -26, 26]) {
            const position =
              segment.point.y === segment.before.y
                ? { x: center.x, y: center.y + offset }
                : { x: center.x + offset, y: center.y }
            const box = labelBox(position)
            if (overlaps(box)) continue
            occupied.push(box)
            return { ...edge, data: { ...edge.data, labelPosition: position } }
          }
          // Narrowed drag corridors can fit the line but not its label; use the nearest clear margin.
          const anchor = relationshipLabelPoint(edge.data.points)
          const margins = occupied
            .flatMap((box) => [
              { x: anchor.x, y: box.top - 16 },
              { x: anchor.x, y: box.bottom + 16 },
              { x: box.left - halfWidth - 4, y: anchor.y },
              { x: box.right + halfWidth + 4, y: anchor.y },
            ])
            .sort(
              (a, b) =>
                Math.hypot(a.x - anchor.x, a.y - anchor.y) -
                Math.hypot(b.x - anchor.x, b.y - anchor.y),
            )
          for (const position of margins) {
            const box = labelBox(position)
            if (overlaps(box)) continue
            occupied.push(box)
            return { ...edge, data: { ...edge.data, labelPosition: position } }
          }
        }
      }
      throw new Error(
        'Relationship labels cannot be placed clearly. Retry to restore automatic layout.',
      )
    }),
  }
}

interface Obstacle {
  left: number
  right: number
  top: number
  bottom: number
}

function intersects(a: DiagramPoint, b: DiagramPoint, boxes: Obstacle[]): boolean {
  return boxes.some((box) =>
    a.x === b.x
      ? a.x > box.left &&
        a.x < box.right &&
        Math.max(a.y, b.y) > box.top &&
        Math.min(a.y, b.y) < box.bottom
      : a.y > box.top &&
        a.y < box.bottom &&
        Math.max(a.x, b.x) > box.left &&
        Math.min(a.x, b.x) < box.right,
  )
}

export function routeDraggedDiagram(
  graph: DiagramGraph,
  measurements: Map<string, DiagramGeometry>,
  rerouteIds?: Set<string>,
): DiagramGraph {
  const boxes = graph.nodes.map((node): Obstacle => {
    const size = measurements.get(node.id)
    if (!size) throw new Error('An Entity measurement is unavailable for routing.')
    return {
      left: node.position.x - 12,
      right: node.position.x + size.width + 12,
      top: node.position.y - 12,
      bottom: node.position.y + size.height + 12,
    }
  })
  const endpoint = (edge: DiagramEdge, role: 'source' | 'target'): DiagramPoint => {
    const nodeId = role === 'source' ? edge.source : edge.target
    const node = graph.nodes.find((item) => item.id === nodeId)
    const port = measurements
      .get(nodeId)
      ?.ports.find(
        (item) => item.id === (role === 'source' ? edge.sourceHandle : edge.targetHandle),
      )
    if (!node || !port) throw new Error('A relationship row handle is unavailable for routing.')
    return { x: node.position.x + port.x, y: node.position.y + port.y }
  }
  const lanes = new Map<string, number>()
  return placeDiagramLabels(
    {
      nodes: graph.nodes,
      edges: graph.edges.map((edge, index) => {
        const identity = `${edge.source}/${edge.sourceHandle}/${edge.target}/${edge.targetHandle}`
        const lane = lanes.get(identity) ?? 0
        lanes.set(identity, lane + 1)
        if (rerouteIds && !rerouteIds.has(edge.id)) return edge
        const source = endpoint(edge, 'source')
        const target = endpoint(edge, 'target')
        const escape = 24 + (index % 8) * 6
        const escapePoint = (point: DiagramPoint, owner: string, direction: 1 | -1) => {
          let distance = escape
          for (let boxIndex = 0; boxIndex < boxes.length; boxIndex++) {
            const box = boxes[boxIndex]
            if (
              graph.nodes[boxIndex].id === owner ||
              Math.max(point.y, point.y + lane * 24) <= box.top ||
              Math.min(point.y, point.y + lane * 24) >= box.bottom
            )
              continue
            const clearance = direction === 1 ? box.left - point.x : point.x - box.right
            if (clearance >= 0) distance = Math.min(distance, clearance - 1)
          }
          return { x: point.x + direction * distance, y: point.y }
        }
        // A dragged card can narrow a corridor; do not extend its escape into the next card.
        const sourceEscape = escapePoint(source, edge.source, 1)
        const targetEscape = escapePoint(target, edge.target, -1)
        const start = { ...sourceEscape, y: source.y + lane * 24 }
        const end = { ...targetEscape, y: target.y + lane * 24 }
        // An orthogonal visibility grid keeps dragged routes out of other Entity cards.
        const xs = [
          ...new Set([
            start.x,
            end.x,
            (start.x + end.x) / 2,
            ...boxes.flatMap((box) => [box.left - escape, box.right + escape]),
          ]),
        ].sort((a, b) => a - b)
        const ys = [
          ...new Set([
            start.y,
            end.y,
            ...boxes.flatMap((box) => [box.top - escape, box.bottom + escape]),
          ]),
        ].sort((a, b) => a - b)
        const key = (x: number, y: number) => y * xs.length + x
        const startKey = key(xs.indexOf(start.x), ys.indexOf(start.y))
        const endKey = key(xs.indexOf(end.x), ys.indexOf(end.y))
        const point = (id: number): DiagramPoint => ({
          x: xs[id % xs.length],
          y: ys[Math.floor(id / xs.length)],
        })
        const queue = [{ id: startKey, score: 0 }]
        const costs = new Map([[startKey, 0]])
        const previous = new Map<number, number>()
        while (queue.length) {
          queue.sort((a, b) => b.score - a.score)
          const current = queue.pop()!
          if (current.id === endKey) break
          const x = current.id % xs.length
          const y = Math.floor(current.id / xs.length)
          const neighbors = [
            ...(x > 0 ? [key(x - 1, y)] : []),
            ...(x + 1 < xs.length ? [key(x + 1, y)] : []),
            ...(y > 0 ? [key(x, y - 1)] : []),
            ...(y + 1 < ys.length ? [key(x, y + 1)] : []),
          ]
          for (const neighbor of neighbors) {
            const a = point(current.id)
            const b = point(neighbor)
            if (intersects(a, b, boxes)) continue
            const parent = previous.get(current.id)
            const turned = parent !== undefined && (point(parent).x === a.x) !== (a.x === b.x)
            const cost =
              costs.get(current.id)! + Math.abs(a.x - b.x) + Math.abs(a.y - b.y) + (turned ? 30 : 0)
            if (cost >= (costs.get(neighbor) ?? Infinity)) continue
            costs.set(neighbor, cost)
            previous.set(neighbor, current.id)
            queue.push({
              id: neighbor,
              score: cost + Math.abs(b.x - end.x) + Math.abs(b.y - end.y),
            })
          }
        }
        if (!costs.has(endKey))
          throw new Error(
            'These Entity positions leave no clear relationship route. Retry to restore automatic layout.',
          )
        const path = [end]
        let cursor = endKey
        while (cursor !== startKey) {
          const parent = previous.get(cursor)
          if (parent === undefined)
            throw new Error('A dragged relationship route could not be completed.')
          path.unshift(point(parent))
          cursor = parent
        }
        return {
          ...edge,
          data: { ...edge.data, points: [source, sourceEscape, ...path, targetEscape, target] },
        }
      }),
    },
    measurements,
  )
}

export function roundedOrthogonalPath(points: DiagramPoint[]): string {
  if (points.length < 2) return ''
  let path = `M ${points[0].x} ${points[0].y}`
  for (let index = 1; index < points.length - 1; index++) {
    const before = points[index - 1]
    const current = points[index]
    const after = points[index + 1]
    const radius = Math.min(
      7,
      Math.hypot(current.x - before.x, current.y - before.y) / 2,
      Math.hypot(after.x - current.x, after.y - current.y) / 2,
    )
    const toward = (other: DiagramPoint) => {
      const distance = Math.hypot(other.x - current.x, other.y - current.y)
      return distance
        ? {
            x: current.x + ((other.x - current.x) / distance) * radius,
            y: current.y + ((other.y - current.y) / distance) * radius,
          }
        : current
    }
    const entry = toward(before)
    const exit = toward(after)
    path += ` L ${entry.x} ${entry.y} Q ${current.x} ${current.y} ${exit.x} ${exit.y}`
  }
  const end = points[points.length - 1]
  return `${path} L ${end.x} ${end.y}`
}

export function relationshipLabelPoint(points: DiagramPoint[]): DiagramPoint {
  let longest = 0
  let center = points[0] ?? { x: 0, y: 0 }
  for (let index = 1; index < points.length; index++) {
    const a = points[index - 1]
    const b = points[index]
    const length = Math.hypot(b.x - a.x, b.y - a.y)
    if (length > longest) {
      longest = length
      center = { x: (a.x + b.x) / 2, y: (a.y + b.y) / 2 }
    }
  }
  return center
}
