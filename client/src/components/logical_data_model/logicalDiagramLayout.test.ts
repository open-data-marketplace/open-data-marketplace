import { describe, expect, it } from 'vitest'
import ELK from 'elkjs/lib/elk.bundled'
import type { DiagramGeometry } from './logicalDiagramGraph'
import { buildLogicalDiagramGraph } from './logicalDiagramGraph'
import { diagramFixture, diagramRelationship } from './logicalDiagramFixtures'
import {
  layoutLogicalDiagram,
  relationshipLabelPoint,
  roundedOrthogonalPath,
  routeDraggedDiagram,
} from './logicalDiagramLayout'

function measuredGraph() {
  const graph = buildLogicalDiagramGraph(diagramFixture())
  const measurements = new Map<string, DiagramGeometry>(
    graph.nodes.map((node) => [
      node.id,
      {
        width: 304,
        height: 98,
        ports: node.data.ports.map((port) => ({
          ...port,
          x: port.side === 'right' ? 304 : 0,
          y: 54,
        })),
      },
    ]),
  )
  return { graph, measurements }
}
describe('Measured Logical Data Model layout', () => {
  it('uses fixed Attribute ports and returns deterministic orthogonal endpoints', async () => {
    const { graph, measurements } = measuredGraph()
    const elk = new ELK()
    const result = await layoutLogicalDiagram(elk, graph, measurements)
    expect(await layoutLogicalDiagram(elk, graph, measurements)).toEqual(result)
    const [source, target] = result.nodes
    const points = result.edges[0].data.points
    expect(points[0]).toEqual({ x: source.position.x + 304, y: source.position.y + 54 })
    expect(points[points.length - 1]).toEqual({ x: target.position.x, y: target.position.y + 54 })
    expect(
      points
        .slice(1)
        .every((point, index) => point.x === points[index].x || point.y === points[index].y),
    ).toBe(true)
  })
  it('requires measured geometry and fails explicitly when ELK omits routes', async () => {
    const { graph, measurements } = measuredGraph()
    await expect(layoutLogicalDiagram(new ELK(), graph, new Map())).rejects.toThrow(
      'could not be measured',
    )
    await expect(
      layoutLogicalDiagram({ layout: async () => ({ id: 'broken' }) }, graph, measurements),
    ).rejects.toThrow('omitted an Entity')
  })
  it('moves routes with dragged row ports and avoids an intervening card', () => {
    const { graph, measurements } = measuredGraph()
    graph.nodes[0].position = { x: 0, y: 100 }
    graph.nodes[1].position = { x: 850, y: 250 }
    graph.nodes.push({
      ...graph.nodes[0],
      id: 'obstacle',
      position: { x: 420, y: 100 },
      data: { ...graph.nodes[0].data, ports: [] },
    })
    measurements.set('obstacle', { width: 304, height: 250, ports: [] })
    const routed = routeDraggedDiagram(graph, measurements)
    expect(routed.edges[0].data.points[0]).toEqual({ x: 304, y: 154 })
    expect(routed.edges[0].data.points[routed.edges[0].data.points.length - 1]).toEqual({
      x: 850,
      y: 304,
    })
    for (let index = 1; index < routed.edges[0].data.points.length; index++) {
      const a = routed.edges[0].data.points[index - 1]
      const b = routed.edges[0].data.points[index]
      expect(a.x === b.x || a.y === b.y).toBe(true)
      if (a.y === b.y && a.y > 100 && a.y < 350)
        expect(Math.max(a.x, b.x) <= 420 || Math.min(a.x, b.x) >= 724).toBe(true)
    }
  })
  it('keeps self-loops and parallel routes distinct', async () => {
    const fixture = diagramFixture()
    fixture.edges.push(diagramRelationship({ id: 'relationship:2', logical_relationship_id: 2 }))
    fixture.edges.push(
      diagramRelationship({
        id: 'relationship:3',
        logical_relationship_id: 3,
        source_node_id: 'entity:2',
        source_handle: 'attribute:2',
        source_attribute: fixture.edges[0].target_attribute,
      }),
    )
    const graph = buildLogicalDiagramGraph(fixture)
    const measurements = new Map(
      graph.nodes.map((node) => [
        node.id,
        {
          width: 304,
          height: 120,
          ports: node.data.ports.map((port) => ({
            ...port,
            x: port.side === 'right' ? 304 : 0,
            y: 54,
          })),
        },
      ]),
    )
    const result = await layoutLogicalDiagram(new ELK(), graph, measurements)
    expect(result.edges[0].data.points).not.toEqual(result.edges[1].data.points)
    expect(result.edges[2].data.points.length).toBeGreaterThan(3)
  })
  it('keeps dragged parallel edges clear when cards leave only a narrow corridor', () => {
    const { graph, measurements } = measuredGraph()
    graph.nodes[0].position = { x: 70, y: 120 }
    graph.nodes[1].position = { x: 426, y: 40 }
    graph.edges = Array.from({ length: 5 }, (_, index) => ({
      ...graph.edges[0],
      id: `parallel:${index}`,
      data: { ...graph.edges[0].data, showLabel: true },
    }))
    const result = routeDraggedDiagram(graph, measurements)
    for (const edge of result.edges) {
      expect(edge.data.points[0]).toEqual({ x: 374, y: 174 })
      expect(edge.data.points[edge.data.points.length - 1]).toEqual({ x: 426, y: 94 })
    }
    expect(new Set(result.edges.map((edge) => roundedOrthogonalPath(edge.data.points))).size).toBe(
      5,
    )
    for (const edge of result.edges) {
      const label = edge.data.labelPosition
      expect(label).toBeDefined()
      if (!label) throw new Error('Expected a visible relationship label')
      const halfWidth = (edge.data.relationship.label.length * 7 + 20) / 2
      for (const node of graph.nodes) {
        const size = measurements.get(node.id)!
        expect(
          label.x - halfWidth < node.position.x + size.width &&
            label.x + halfWidth > node.position.x &&
            label.y - 12 < node.position.y + size.height &&
            label.y + 12 > node.position.y,
        ).toBe(false)
      }
    }
  })
  it('rounds bends and positions labels on a long segment', () => {
    const points = [
      { x: 0, y: 0 },
      { x: 100, y: 0 },
      { x: 100, y: 40 },
    ]
    expect(roundedOrthogonalPath(points)).toContain('Q 100 0')
    expect(relationshipLabelPoint(points)).toEqual({ x: 50, y: 0 })
  })
})
