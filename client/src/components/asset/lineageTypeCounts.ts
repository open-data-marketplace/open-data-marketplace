import type { LineageNode } from '../../services/generated/lineage_node'

export function lineageTypeCounts(nodes: readonly Pick<LineageNode, 'asset_type'>[]): string {
  // Mixed lanes count each physical kind independently, including after a graph search hides nodes.
  const counts = new Map<string, { name: string; total: number }>()
  for (const node of nodes) {
    const type = node.asset_type
    const group = counts.get(type.code) ?? { name: type.name.toLocaleLowerCase(), total: 0 }
    group.total += 1
    counts.set(type.code, group)
  }
  return [...counts.entries()]
    .sort(([left], [right]) => left.localeCompare(right))
    .map(([, { name, total }]) => `${total} ${name}${total === 1 ? '' : 's'}`)
    .join(' · ')
}
