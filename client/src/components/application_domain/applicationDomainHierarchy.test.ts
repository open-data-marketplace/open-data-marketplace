import { describe, expect, it } from 'vitest'
import type { ApplicationDomain } from '../../services/applicationDomains'
import {
  buildApplicationDomainTree,
  findApplicationDomainMatches,
  getApplicationDomainAncestors,
} from './applicationDomainHierarchy'

const domains: ApplicationDomain[] = [
  {
    id: 3,
    name: 'Claims',
    description: 'Claims',
    application_domain_owner_id: 1,
    parent_application_domain_id: 2,
  },
  {
    id: 2,
    name: 'Insurance',
    description: 'Policy',
    application_domain_owner_id: 1,
    parent_application_domain_id: null,
  },
  {
    id: 1,
    name: 'Banking',
    description: 'Retail',
    application_domain_owner_id: 2,
    parent_application_domain_id: null,
  },
  {
    id: 4,
    name: 'Pensions',
    description: 'Retirement',
    application_domain_owner_id: 1,
    parent_application_domain_id: 99,
  },
]

describe('application-domain hierarchy', () => {
  it('builds stable roots and nests children while keeping orphaned domains visible', () => {
    const tree = buildApplicationDomainTree(domains)
    expect(tree.map(({ domain }) => domain.name)).toEqual(['Banking', 'Insurance', 'Pensions'])
    expect(tree[1].children.map(({ domain }) => domain.name)).toEqual(['Claims'])
  })

  it('finds ancestors in root-to-parent order without looping through malformed data', () => {
    expect(getApplicationDomainAncestors(3, domains)).toEqual([2])
    expect(getApplicationDomainAncestors(404, domains)).toEqual([])
  })

  it('matches names, descriptions and owner names case-insensitively', () => {
    expect(findApplicationDomainMatches(domains, 'ALICE', new Map([[1, 'Alice Example']]))).toEqual(
      new Set([2, 3, 4]),
    )
    expect(findApplicationDomainMatches(domains, '  ', new Map())).toEqual(new Set())
  })
})
