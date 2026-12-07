import type { Domain } from '../../services/domains'
import { buildFilterTree } from '../shared/filterTree'
import type { FilterOption } from '../shared/FilterDropdown.vue'

export function domainFilterOptions(
  domains: Pick<Domain, 'id' | 'name' | 'parent_domain_id'>[],
  directCounts?: ReadonlyMap<number, number>,
): FilterOption[] {
  const options = domains
    .map((domain) => ({
      value: String(domain.id),
      label: domain.name,
      parentValue: domain.parent_domain_id == null ? null : String(domain.parent_domain_id),
      count: directCounts ? (directCounts.get(domain.id) ?? 0) : undefined,
    }))
    .sort((a, b) => a.label.localeCompare(b.label))
  if (!directCounts) return options
  // Data Products have exactly one domain_id: these complete direct facets are disjoint.
  const totals = new Map<string, number>()
  for (const node of buildFilterTree(options).postorder) {
    totals.set(
      node.option.value,
      node.children.reduce(
        (sum, child) => sum + totals.get(child.option.value)!,
        node.option.count ?? 0,
      ),
    )
  }
  return options.map((option) => ({ ...option, count: totals.get(option.value) }))
}
