import { vi } from 'vitest'
import type { BusinessTerm } from '../../services/businessTerms'
import type { RelationshipType, TermRelationship } from '../../services/relationships'

export const subjectTerm: BusinessTerm = {
  id: 30,
  glossary_id: 20,
  parent_id: null,
  parent: null,
  current: true,
  version: 1,
  archived: false,
  name: 'Customer',
  definition: 'A person who holds a product.',
  status: 'published',
  business_term_owner_id: 1,
  published_revision_id: 80,
  working_revision_id: null,
  row_version: 3,
  created_at: '2024-10-02T10:24:00',
  updated_at: '2024-10-03T11:45:00',
}

export const accountTerm: BusinessTerm = {
  ...subjectTerm,
  id: 31,
  glossary_id: 21,
  name: 'Account',
  definition: 'A ledger of transactions.',
  published_revision_id: 81,
}

export const ownsType: RelationshipType = {
  id: 5,
  glossary_id: 20,
  key: 'owns',
  label: 'owns',
  description: '',
  inverse_label: 'is owned by',
  hierarchical: false,
  acyclic: false,
  allow_self: false,
  state: 'active',
  retired_at: null,
  retired_by_id: null,
  created_by_id: 1,
  updated_by_id: 1,
  row_version: 1,
  created_at: '2024-10-02T10:24:00',
  updated_at: '2024-10-02T10:24:00',
}

export function relationship(overrides: Partial<TermRelationship> = {}): TermRelationship {
  return {
    id: 100,
    direction: 'outgoing',
    subject_term_id: 30,
    subject_name: 'Customer',
    subject_glossary_id: 20,
    relationship_type_id: 5,
    type_key: 'owns',
    type_label: 'owns',
    type_inverse_label: 'is owned by',
    object_term_id: 31,
    object_name: 'Account',
    object_glossary_id: 21,
    owning_glossary_id: 20,
    state: 'published',
    is_critical: false,
    pending_retirement: false,
    introduced_revision_id: 80,
    retired_revision_id: null,
    created_by_id: 1,
    updated_by_id: 1,
    row_version: 2,
    created_at: '2024-10-02T10:24:00',
    updated_at: '2024-10-02T10:24:00',
    ...overrides,
  }
}

export const glossaries = [
  {
    id: 20,
    name: 'Customer glossary',
    description: '',
    domain_id: 10,
    glossary_owner_id: 1,
    status: 'public',
    allow_incoming_cross_glossary_relationships: true,
    allow_outgoing_cross_glossary_relationships: true,
  },
  {
    id: 21,
    name: 'Finance glossary',
    description: '',
    domain_id: 10,
    glossary_owner_id: 2,
    status: 'public',
    allow_incoming_cross_glossary_relationships: true,
    allow_outgoing_cross_glossary_relationships: false,
  },
]

export const json = (body: unknown, status = 200) =>
  new Response(status === 204 ? null : JSON.stringify(body), {
    status,
    headers: { 'Content-Type': 'application/json' },
  })

export type Handler = (url: URL, init?: RequestInit) => Response | undefined

export function stubFetch(handler: Handler) {
  const mock = vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
    const url = new URL(String(input), 'http://localhost')
    const response = handler(url, init)
    if (!response)
      throw new Error(`Unexpected request: ${init?.method ?? 'GET'} ${url.pathname}${url.search}`)
    return response
  })
  vi.stubGlobal('fetch', mock)
  return mock
}

export const calls = (mock: ReturnType<typeof stubFetch>, method: string, path: string) =>
  mock.mock.calls.filter(
    ([input, init]) =>
      (init?.method ?? 'GET') === method && String(input).split('?')[0] === `/api${path}`,
  )
