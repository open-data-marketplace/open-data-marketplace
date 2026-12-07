import type { ApplicationDomain } from '../../services/applicationDomains'

export interface ApplicationDomainTreeNode {
  domain: ApplicationDomain
  children: ApplicationDomainTreeNode[]
}

export function buildApplicationDomainTree(
  domains: ApplicationDomain[],
): ApplicationDomainTreeNode[] {
  const nodes = new Map(
    domains.map((domain) => [domain.id, { domain, children: [] as ApplicationDomainTreeNode[] }]),
  )
  const roots: ApplicationDomainTreeNode[] = []

  for (const node of nodes.values()) {
    const parentId = node.domain.parent_application_domain_id
    const parent = parentId == null ? undefined : nodes.get(parentId)
    if (parent) parent.children.push(node)
    else roots.push(node)
  }

  const sortChildren = (siblings: ApplicationDomainTreeNode[]) => {
    siblings.sort((left, right) => left.domain.name.localeCompare(right.domain.name))
    siblings.forEach((node) => sortChildren(node.children))
  }
  sortChildren(roots)
  return roots
}

export function getApplicationDomainAncestors(
  domainId: number,
  domains: ApplicationDomain[],
): number[] {
  const byId = new Map(domains.map((domain) => [domain.id, domain]))
  const ancestors: number[] = []
  const visited = new Set([domainId])
  let parentId = byId.get(domainId)?.parent_application_domain_id ?? null

  while (parentId !== null && !visited.has(parentId)) {
    visited.add(parentId)
    ancestors.unshift(parentId)
    parentId = byId.get(parentId)?.parent_application_domain_id ?? null
  }
  return ancestors
}

export function findApplicationDomainMatches(
  domains: ApplicationDomain[],
  query: string,
  ownerNames: Map<number, string>,
): Set<number> {
  const normalizedQuery = query.trim().toLocaleLowerCase()
  if (!normalizedQuery) return new Set()

  return new Set(
    domains
      .filter((domain) =>
        `${domain.name} ${domain.description} ${ownerNames.get(domain.application_domain_owner_id) ?? ''}`
          .toLocaleLowerCase()
          .includes(normalizedQuery),
      )
      .map((domain) => domain.id),
  )
}
