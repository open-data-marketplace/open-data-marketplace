import type { FilterOption } from './FilterDropdown.vue'

export interface FilterTreeNode {
  option: FilterOption
  parent?: FilterTreeNode
  children: FilterTreeNode[]
}

export function buildFilterTree(options: FilterOption[]) {
  const nodes = new Map<string, FilterTreeNode>()
  const issues: string[] = []
  for (const option of options) {
    if (nodes.has(option.value)) issues.push(`Duplicate domain ID: ${option.value}.`)
    else nodes.set(option.value, { option, children: [] })
  }
  // Detach invalid edges so every option remains reachable without recursive cycles.
  const visited = new Set<string>()
  for (const node of nodes.values()) {
    const path = new Set<string>()
    let current: FilterTreeNode | undefined = node
    while (current && !visited.has(current.option.value)) {
      const value = current.option.value
      const parentValue: string | null | undefined = current.option.parentValue
      path.add(value)
      const parent: FilterTreeNode | undefined =
        parentValue == null ? undefined : nodes.get(parentValue)
      if (parentValue != null && !parent) issues.push(`Missing parent for domain ID: ${value}.`)
      if (parent && path.has(parent.option.value)) {
        issues.push(`Circular parent for domain ID: ${value}.`)
        break
      }
      current.parent = parent
      current = parent
    }
    for (const value of path) visited.add(value)
  }
  const roots: FilterTreeNode[] = []
  for (const node of nodes.values()) {
    if (node.parent) node.parent.children.push(node)
    else roots.push(node)
  }
  // Preserve the caller's sibling order and prepare one reusable bottom-up traversal.
  const ordered: FilterTreeNode[] = []
  const pending = [...roots].reverse()
  while (pending.length) {
    const node = pending.pop()!
    ordered.push(node)
    for (let index = node.children.length - 1; index >= 0; index--)
      pending.push(node.children[index])
  }
  return { roots, nodes, ordered, postorder: [...ordered].reverse(), issues }
}

export type FilterTree = ReturnType<typeof buildFilterTree>

export function treeSelection(tree: FilterTree, values: string[]) {
  const selected = new Set(values)
  const states = new Map<
    string,
    { total: number; selected: number; checked: boolean; mixed: boolean }
  >()
  // Complete child selections also include the parent's directly assigned catalogue entries.
  for (const { option, children } of tree.postorder) {
    let total = 0
    let count = 0
    for (const child of children) {
      const state = states.get(child.option.value)!
      total += state.total
      count += state.selected
    }
    if (!option.disabled) {
      if (total > 0 && count === total) selected.add(option.value)
      total += 1
      if (selected.has(option.value)) count += 1
    }
    states.set(option.value, {
      total,
      selected: count,
      checked: total ? count === total : selected.has(option.value),
      mixed: count > 0 && count < total,
    })
  }
  return {
    states,
    values: [
      ...tree.ordered
        .filter((node) => selected.has(node.option.value))
        .map((node) => node.option.value),
      ...[...selected].filter((value) => !tree.nodes.has(value)).sort(),
    ],
  }
}
