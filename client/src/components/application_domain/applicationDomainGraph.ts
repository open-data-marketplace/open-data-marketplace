import type { ApplicationDomain } from '../../services/applicationDomains'
import type { ExplorerSource } from '../../services/sourceSystems'
import {
  getApplicationDomainAncestors,
  findApplicationDomainMatches,
} from './applicationDomainHierarchy'

export const enterpriseRootId = 'virtual:enterprise-root'
export const domainNodeId = (id: number) => `domain:${id}`
export const sourceNodeId = (id: number) => `source-system:${id}`
export const moreSourcesNodeId = (id: number) => `sources-more:${id}`
export const SOURCE_PAGE_SIZE = 8
export const EXPAND_ALL_SOURCE_LIMIT = 100
export const GRAPH_NODE_WIDTH = 300
export const GRAPH_NODE_HEIGHT = 108

export type ExplorerEdgeType = 'domain-hierarchy' | 'source-system-association'
export type ExplorerGraphItem =
  | { kind: 'root'; id: string }
  | {
      kind: 'domain'
      id: string
      domain: ApplicationDomain
      hasChildren: boolean
      expanded: boolean
      matches: boolean
    }
  | { kind: 'source'; id: string; source: ExplorerSource; matches: boolean }
  | { kind: 'more'; id: string; domainId: number; remaining: number }
export interface ExplorerGraphEdge {
  id: string
  source: string
  target: string
  kind: ExplorerEdgeType
}
export interface ExplorerGraph {
  items: ExplorerGraphItem[]
  edges: ExplorerGraphEdge[]
  unassignedMatches: ExplorerSource[]
}

const alphabetically = (left: { name: string; id: number }, right: { name: string; id: number }) =>
  left.name.localeCompare(right.name) || left.id - right.id

export function groupDomainSources(sources: ExplorerSource[]) {
  // Source leaves belong only to their saved application-domain association.
  const groups = new Map<number, ExplorerSource[]>()
  for (const source of sources) {
    if (source.application_domain_id == null) continue
    const group = groups.get(source.application_domain_id) ?? []
    group.push(source)
    groups.set(source.application_domain_id, group)
  }
  for (const group of groups.values()) group.sort(alphabetically)
  return groups
}

export function buildExplorerGraph(options: {
  domains: ApplicationDomain[]
  sources: ExplorerSource[]
  ownerNames: Map<number, string>
  search: string
  ownerFilter: string
  expanded: Set<number>
  sourceLimits: Map<number, number>
  rootExpanded: boolean
}): ExplorerGraph {
  // Filter results retain their ancestors; sources remain distinct terminal catalogue entities.
  const { domains, sources, search, ownerNames, ownerFilter, expanded, sourceLimits } = options
  const query = search.trim().toLocaleLowerCase()
  const domainMatches = findApplicationDomainMatches(domains, search, ownerNames)
  const sourceMatches = new Set(
    sources
      .filter(
        (source) =>
          query &&
          `${source.name} ${source.source_type} ${source.description ?? ''}`
            .toLocaleLowerCase()
            .includes(query),
      )
      .map((source) => source.id),
  )
  const byId = new Map(domains.map((domain) => [domain.id, domain]))
  const groups = groupDomainSources(sources)
  const children = new Map<number, ApplicationDomain[]>()
  for (const domain of domains) {
    const parent = domain.parent_application_domain_id
    if (parent == null || !byId.has(parent)) continue
    const siblings = children.get(parent) ?? []
    siblings.push(domain)
    children.set(parent, siblings)
  }
  for (const siblings of children.values()) siblings.sort(alphabetically)
  const included = new Set<number>()
  const forcedExpanded = new Set<number>()
  for (const domain of domains) {
    const owned =
      ownerFilter === 'all' || domain.application_domain_owner_id === Number(ownerFilter)
    if (
      !owned ||
      (query &&
        !domainMatches.has(domain.id) &&
        !(groups.get(domain.id) ?? []).some((source) => sourceMatches.has(source.id)))
    )
      continue
    included.add(domain.id)
    for (const ancestor of getApplicationDomainAncestors(domain.id, domains)) {
      included.add(ancestor)
      if (query || ownerFilter !== 'all') forcedExpanded.add(ancestor)
    }
    if (query) forcedExpanded.add(domain.id)
  }
  const graph: ExplorerGraph = {
    items: [{ kind: 'root', id: enterpriseRootId }],
    edges: [],
    unassignedMatches:
      query && ownerFilter === 'all'
        ? sources
            .filter(
              (source) => source.application_domain_id == null && sourceMatches.has(source.id),
            )
            .sort(alphabetically)
        : [],
  }
  if (!options.rootExpanded && !query && ownerFilter === 'all') return graph
  const visited = new Set<number>()
  const visit = (domain: ApplicationDomain, parent: string) => {
    if (!included.has(domain.id) || visited.has(domain.id)) return
    visited.add(domain.id)
    const id = domainNodeId(domain.id)
    const domainChildren = children.get(domain.id) ?? []
    const domainSources = groups.get(domain.id) ?? []
    const isExpanded = expanded.has(domain.id) || forcedExpanded.has(domain.id)
    graph.items.push({
      kind: 'domain',
      id,
      domain,
      hasChildren: domainChildren.length > 0 || domainSources.length > 0,
      expanded: isExpanded,
      matches: !!query && domainMatches.has(domain.id),
    })
    graph.edges.push({
      id: `${parent}->${id}`,
      source: parent,
      target: id,
      kind: 'domain-hierarchy',
    })
    if (!isExpanded) return
    domainChildren.forEach((child) => visit(child, id))
    const relevantSources =
      ownerFilter !== 'all' && domain.application_domain_owner_id !== Number(ownerFilter)
        ? []
        : query && !domainMatches.has(domain.id)
          ? domainSources.filter((source) => sourceMatches.has(source.id))
          : domainSources
    const limit = sourceLimits.get(domain.id) ?? SOURCE_PAGE_SIZE
    for (const source of relevantSources.slice(0, limit)) {
      const sourceId = sourceNodeId(source.id)
      graph.items.push({
        kind: 'source',
        id: sourceId,
        source,
        matches: sourceMatches.has(source.id),
      })
      graph.edges.push({
        id: `${id}->${sourceId}`,
        source: id,
        target: sourceId,
        kind: 'source-system-association',
      })
    }
    if (relevantSources.length > limit) {
      const moreId = moreSourcesNodeId(domain.id)
      graph.items.push({
        kind: 'more',
        id: moreId,
        domainId: domain.id,
        remaining: relevantSources.length - limit,
      })
      graph.edges.push({
        id: `${id}->${moreId}`,
        source: id,
        target: moreId,
        kind: 'source-system-association',
      })
    }
  }
  domains
    .filter(
      (domain) =>
        domain.parent_application_domain_id == null ||
        !byId.has(domain.parent_application_domain_id),
    )
    .sort(alphabetically)
    .forEach((domain) => visit(domain, enterpriseRootId))
  return graph
}
