import { describe, expect, it } from 'vitest'
import type { ApplicationDomain } from '../../services/applicationDomains'
import type { ExplorerSource } from '../../services/sourceSystems'
import {
  buildExplorerGraph,
  enterpriseRootId,
  groupDomainSources,
  SOURCE_PAGE_SIZE,
} from './applicationDomainGraph'

const domains: ApplicationDomain[] = [
  {
    id: 1,
    name: 'Insurance',
    description: '',
    application_domain_owner_id: 1,
    parent_application_domain_id: null,
  },
  {
    id: 2,
    name: 'Life',
    description: '',
    application_domain_owner_id: 2,
    parent_application_domain_id: 1,
  },
]
const source = (
  id: number,
  application_domain_id: number | null = 2,
  name = `Source ${id}`,
): ExplorerSource => ({ id, name, source_type: 'mysql', is_active: true, application_domain_id })
function build(overrides: Partial<Parameters<typeof buildExplorerGraph>[0]> = {}) {
  return buildExplorerGraph({
    domains,
    sources: [source(1), source(2)],
    ownerNames: new Map(),
    expanded: new Set([1, 2]),
    sourceLimits: new Map(),
    rootExpanded: true,
    search: '',
    ownerFilter: 'all',
    ...overrides,
  })
}
describe('application-domain graph construction', () => {
  it('keeps the enterprise root virtual and gives entities stable distinct IDs and edge kinds', () => {
    const graph = build()
    expect(graph.items.map((item) => item.id)).toEqual([
      enterpriseRootId,
      'domain:1',
      'domain:2',
      'source-system:1',
      'source-system:2',
    ])
    expect(graph.edges.map((edge) => [edge.source, edge.target, edge.kind])).toEqual([
      [enterpriseRootId, 'domain:1', 'domain-hierarchy'],
      ['domain:1', 'domain:2', 'domain-hierarchy'],
      ['domain:2', 'source-system:1', 'source-system-association'],
      ['domain:2', 'source-system:2', 'source-system-association'],
    ])
    expect(graph.edges.some((edge) => edge.source.startsWith('source-system:'))).toBe(false)
  })
  it('sorts siblings and source leaves by name, breaking ties by identity without mutating inputs', () => {
    const sources = [source(3, 2, 'B'), source(2, 2, 'A'), source(1, 2, 'A')]
    expect(
      groupDomainSources(sources)
        .get(2)
        ?.map((item) => item.id),
    ).toEqual([1, 2, 3])
    expect(sources.map((item) => item.id)).toEqual([3, 2, 1])
  })
  it('bounds large source groups and reveals subsequent leaves without losing identity', () => {
    const sources = Array.from({ length: 20 }, (_, i) =>
      source(i + 1, 2, `Source ${String(i).padStart(2, '0')}`),
    )
    const graph = build({ sources })
    expect(graph.items.filter((item) => item.kind === 'source')).toHaveLength(SOURCE_PAGE_SIZE)
    expect(graph.items[graph.items.length - 1]).toEqual({
      kind: 'more',
      id: 'sources-more:2',
      domainId: 2,
      remaining: 12,
    })
    const expanded = build({ sources, sourceLimits: new Map([[2, 16]]) })
    expect(expanded.items.filter((item) => item.kind === 'source')).toHaveLength(16)
    expect(expanded.items[expanded.items.length - 1]).toMatchObject({ remaining: 4 })
  })
  it('finds source matches outside the initial slice and forces only their ancestor context open', () => {
    const sources = Array.from({ length: 30 }, (_, i) => source(i + 1))
    const graph = build({ sources, search: 'Source 29', expanded: new Set() })
    expect(graph.items.map((item) => item.id)).toEqual([
      enterpriseRootId,
      'domain:1',
      'domain:2',
      'source-system:29',
    ])
    expect(graph.items[graph.items.length - 1]).toMatchObject({ matches: true })
  })
  it('does not fabricate associations for unassigned sources or empty domains', () => {
    const sources = [source(9, null, 'Unassigned')]
    expect(build({ sources }).items.filter((item) => item.kind === 'source')).toEqual([])
    const graph = build({ sources, search: 'Unassigned' })
    expect(graph.items).toEqual([{ kind: 'root', id: enterpriseRootId }])
    expect(graph.unassignedMatches).toEqual(sources)
    expect(build({ domains: [], sources: [] }).items).toEqual([
      { kind: 'root', id: enterpriseRootId },
    ])
  })
  it('preserves the root and top level on Collapse all, but permits collapsing the root itself', () => {
    expect(build({ expanded: new Set() }).items.map((item) => item.id)).toEqual([
      enterpriseRootId,
      'domain:1',
    ])
    expect(build({ rootExpanded: false }).items.map((item) => item.id)).toEqual([enterpriseRootId])
  })
  it('retains parent context for owner filtering without leaking unrelated source leaves', () => {
    const graph = build({
      ownerFilter: '2',
      expanded: new Set([2]),
      sources: [source(3, 1), source(4, 2)],
    })
    expect(graph.items.map((item) => item.id)).toEqual([
      enterpriseRootId,
      'domain:1',
      'domain:2',
      'source-system:4',
    ])
    expect(build({ ownerFilter: '1', search: 'Source 4' }).items).toHaveLength(1)
  })
})
