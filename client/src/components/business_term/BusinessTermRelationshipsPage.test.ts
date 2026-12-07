import { flushPromises, mount } from '@vue/test-utils'
import { afterEach, describe, expect, it, vi } from 'vitest'
import type { User } from '../../services/auth'
import BusinessTermRelationshipsPage from './BusinessTermRelationshipsPage.vue'

const user: User = {
  id: 1,
  username: 'a',
  firstname: 'A',
  lastname: 'B',
  email: 'a@x.nl',
  is_disabled: false,
  roles_and_responsibilities: [],
  role: 'guest',
}
const term = {
  id: 30,
  glossary_id: 20,
  current: true,
  version: 1,
  archived: false,
  name: 'Customer',
  definition: 'd',
  status: 'published',
  business_term_owner_id: 1,
  published_revision_id: 80,
  working_revision_id: null,
  row_version: 1,
  created_at: '2024-01-01T00:00:00',
  updated_at: '2024-01-01T00:00:00',
}
const node = (id: number, name: string, isRoot = false, more = 0) => ({
  id,
  name,
  definition_preview: `${name} def`,
  glossary_id: 20,
  glossary_name: 'Customer glossary',
  published_revision_id: id,
  distance_from_root: isRoot ? 0 : 1,
  is_root: isRoot,
  more_neighbors: more,
})
const graph = {
  mode: 'term_neighborhood',
  root_id: 30,
  nodes: [node(30, 'Customer', true), node(31, 'Account', false, 2)],
  edges: [
    {
      id: 1,
      source_term_id: 30,
      target_term_id: 31,
      relationship_type_id: 5,
      type_key: 'owns',
      type_label: 'owns',
      type_inverse_label: null,
      owning_glossary_id: 20,
      direction: 'outgoing',
    },
  ],
  limits: { depth: 1, node_limit: 100, edge_limit: 200 },
  truncation: { truncated: false, reasons: [], next_cursor: null },
}
const json = (body: unknown, status = 200) =>
  Promise.resolve(
    new Response(JSON.stringify(body), { status, headers: { 'Content-Type': 'application/json' } }),
  )
const canvasStub = {
  template: '<div data-test="canvas" />',
  props: ['display', 'selectedTermId', 'matchedTermIds'],
  methods: { fit() {}, zoomIn() {}, zoomOut() {}, focusNode() {} },
}

function mountPage(graphResponse: () => Promise<Response>) {
  const calls: string[] = []
  vi.stubGlobal(
    'fetch',
    vi.fn((url: string) => {
      calls.push(url)
      if (url.includes('/graph')) return graphResponse()
      if (url.includes('/glossaries/20'))
        return json({
          id: 20,
          name: 'Customer glossary',
          description: '',
          domain_id: 10,
          glossary_owner_id: 1,
          status: 'public',
        })
      if (url.includes('/business-terms/30')) return json(term)
      return json({})
    }),
  )
  return {
    calls,
    wrapper: mount(BusinessTermRelationshipsPage, {
      props: { termId: 30, currentUser: user },
      global: { stubs: { RelationshipGraphCanvas: canvasStub } },
    }),
  }
}

afterEach(() => vi.unstubAllGlobals())

describe('BusinessTermRelationshipsPage', () => {
  it('shows tabs, the explorer and expands a selected term', async () => {
    const { wrapper, calls } = mountPage(() => json(graph))
    await flushPromises()
    expect(wrapper.find('[aria-label="Business term sections"] [aria-current="page"]').text()).toBe(
      'Relationships',
    )
    expect(wrapper.text()).toContain('Term relationships')
    expect(wrapper.find('.marketplace-brand-statement').exists()).toBe(false)
    expect(wrapper.get('.entity-hero--bleed').attributes('data-hero-variant')).toBe('neutral')
    expect(wrapper.find('.app-breadcrumb--overlay').exists()).toBe(true)
    expect(calls.filter((url) => url.includes('/graph'))[0]).toContain('direction=both')

    wrapper.findComponent(canvasStub).vm.$emit('select', 31)
    await flushPromises()
    expect(wrapper.text()).toContain('Account def')
    await wrapper
      .findAll('button')
      .find((b) => b.text() === 'Expand relationships')!
      .trigger('click')
    await flushPromises()
    expect(calls.some((url) => url.includes('/business-terms/31/graph'))).toBe(true)
  })

  it('offers a list alternative and edit navigation', async () => {
    const { wrapper } = mountPage(() => json(graph))
    await flushPromises()
    await wrapper
      .findAll('button')
      .find((b) => b.text() === 'Show as list')!
      .trigger('click')
    expect(wrapper.find('table').text()).toContain('Account')
    await wrapper.find('.business-term-edit-button').trigger('click')
    expect(wrapper.emitted('edit')?.[0]).toEqual([30])
  })

  it('reports an empty graph and load errors with retry', async () => {
    const empty = mountPage(() =>
      json({ ...graph, nodes: [node(30, 'Customer', true)], edges: [] }),
    )
    await flushPromises()
    expect(empty.wrapper.text()).toContain('No published relationships to display.')
    const failing = mountPage(() => json({ detail: 'x' }, 500))
    await flushPromises()
    expect(failing.wrapper.find('[role="alert"]').text()).toContain('could not be loaded')
    expect(failing.wrapper.findAll('button').some((b) => b.text() === 'Retry')).toBe(true)
    const unavailable = mountPage(() => json({ detail: 'Business term not found' }, 404))
    await flushPromises()
    expect(unavailable.wrapper.find('[role="alert"]').exists()).toBe(false)
    expect(unavailable.wrapper.text()).toContain('only shows published business terms')
  })
})
