import { describe, expect, it } from 'vitest'
import {
  buildLogicalDiagramGraph,
  cardinalityLabel,
  diagramHandleId,
  highlightRelationship,
} from './logicalDiagramGraph'
import { diagramAttribute, diagramFixture, diagramRelationship } from './logicalDiagramFixtures'

describe('Logical Data Model graph adapter', () => {
  it('preserves published ordering and stable semantic row ports', () => {
    const graph = buildLogicalDiagramGraph(diagramFixture())
    expect(graph.nodes.map((node) => node.id)).toEqual(['entity:1', 'entity:2'])
    expect(graph.nodes[0].data.entity.attributes.map((attribute) => attribute.id)).toEqual([1, 3])
    expect(graph.edges[0].sourceHandle).toBe('attribute:1:source:right')
    expect(graph.edges[0].targetHandle).toBe('attribute:2:target:left')
    expect(graph.nodes[0].data.ports[0].semanticId).toBe('attribute:1')
  })
  it('rejects mismatched Attribute ownership instead of silently omitting edges', () => {
    const fixture = diagramFixture()
    fixture.edges[0].target_handle = 'attribute:1'
    expect(() => buildLogicalDiagramGraph(fixture)).toThrow('does not belong')
    fixture.edges[0].target_handle = null
    expect(() => buildLogicalDiagramGraph(fixture)).toThrow('incomplete Attribute mapping')
  })
  it('rejects missing entities, duplicate identities and unmapped Attribute references', () => {
    const fixture = diagramFixture()
    fixture.edges[0].source_node_id = 'entity:missing'
    expect(() => buildLogicalDiagramGraph(fixture)).toThrow('Entity missing')
    fixture.edges[0].source_node_id = 'entity:1'
    fixture.nodes[1].attributes.push(diagramAttribute(1))
    expect(() => buildLogicalDiagramGraph(fixture)).toThrow('duplicate Attribute')
  })
  it('uses distinct Entity-level handles without inventing Attribute endpoints', () => {
    const fixture = diagramFixture()
    fixture.edges = [
      diagramRelationship({
        source_handle: null,
        target_handle: null,
        source_attribute: null,
        target_attribute: null,
      }),
    ]
    const graph = buildLogicalDiagramGraph(fixture)
    expect(graph.edges[0].sourceHandle).toBe(diagramHandleId(null, 'source'))
    expect(graph.nodes[0].data.ports[0].semanticId).toBeNull()
  })
  it('groups composite selection, renders each pair and labels the relationship once', () => {
    const fixture = diagramFixture()
    fixture.edges.push(
      diagramRelationship({
        id: 'relationship:1:pair:2',
        source_handle: 'attribute:3',
        target_handle: 'attribute:4',
        source_attribute: { id: 3, name: 'country_code', code: 'COUNTRY_CODE' },
        target_attribute: { id: 4, name: 'policy_number', code: 'POLICY_NUMBER' },
        attribute_pair_ordinal: 1,
      }),
    )
    const graph = highlightRelationship(buildLogicalDiagramGraph(fixture), 1)
    expect(graph.edges.map((edge) => edge.data.showLabel)).toEqual([true, false])
    expect(graph.edges.every((edge) => edge.data.highlighted)).toBe(true)
    expect(graph.nodes[0].data.highlightedHandles).toEqual(['attribute:1', 'attribute:3'])
  })
  it('supports parallel edges, shared Attribute handles, self-references and external nodes', () => {
    const fixture = diagramFixture()
    fixture.edges.push(diagramRelationship({ id: 'relationship:2', logical_relationship_id: 2 }))
    fixture.edges.push(
      diagramRelationship({
        id: 'relationship:3',
        logical_relationship_id: 3,
        target_node_id: 'entity:1',
        target_handle: 'attribute:3',
        target_attribute: { id: 3, name: 'parent_party_id', code: 'PARENT_PARTY_ID' },
      }),
    )
    fixture.nodes[1].logical_data_model_id = 9
    const graph = buildLogicalDiagramGraph(fixture)
    expect(graph.nodes[0].data.ports).toHaveLength(2)
    expect(graph.nodes[1].data.external).toBe(true)
    expect(graph.edges[2].source).toBe(graph.edges[2].target)
  })
  it('handles an empty published model without mock nodes', () => {
    const fixture = diagramFixture()
    fixture.nodes = []
    fixture.edges = []
    expect(buildLogicalDiagramGraph(fixture)).toEqual({ nodes: [], edges: [] })
  })
  it.each([
    ['EXACTLY_ONE', '1'],
    ['ZERO_OR_ONE', '0..1'],
    ['ZERO_OR_MANY', '0..N'],
    ['ONE_OR_MANY', '1..N'],
    ['MANY', 'N'],
    ['UNSPECIFIED', null],
  ] as const)('renders %s cardinality without guessing its bounds', (value, label) => {
    expect(
      cardinalityLabel({ value, minimum: null, maximum: null, maximum_is_unbounded: false }),
    ).toBe(label)
    expect(cardinalityLabel(null)).toBeNull()
  })
})
