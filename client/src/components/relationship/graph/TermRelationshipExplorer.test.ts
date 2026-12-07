import { entityVisualTokens } from '../../shared/entityVisuals'
import { flushPromises, mount } from '@vue/test-utils'
import { afterEach, describe, expect, it, vi } from 'vitest'
import TermRelationshipExplorer from './TermRelationshipExplorer.vue'

const term = (id: number, isRoot = false) => ({
  id,
  name: `Term ${id}`,
  definition_preview: `Definition ${id}`,
  glossary_id: 1,
  glossary_name: 'Glossary',
  published_revision_id: id * 10,
  distance_from_root: isRoot ? 0 : 1,
  is_root: isRoot,
  more_neighbors: 0,
})
const relationship = (id: number, source: number, target: number) => ({
  id,
  source_term_id: source,
  target_term_id: target,
  relationship_type_id: 7,
  type_key: 'owns',
  type_label: 'owns',
  type_inverse_label: null,
  owning_glossary_id: 1,
  direction: 'outgoing',
})
const graphResponse = (root: number, nodes: unknown[], edges: unknown[] = []) => ({
  mode: 'term_neighborhood',
  root_id: root,
  nodes,
  edges,
  limits: {
    depth: 1,
    node_limit: 100,
    edge_limit: 200,
    direction: 'both',
    relationship_type_ids: [],
  },
  truncation: { truncated: false, reasons: [], next_cursor: null },
})
const json = (body: unknown, status = 200) =>
  new Response(JSON.stringify(body), { status, headers: { 'Content-Type': 'application/json' } })

function stubGraphApi(handler: (termId: number) => Response | Promise<Response>) {
  const fetchMock = vi.fn(async (input: RequestInfo | URL) => {
    const match = /\/api\/business-terms\/(\d+)\/graph\?/.exec(String(input))
    if (!match) throw new Error(`Unexpected request: ${String(input)}`)
    return handler(Number(match[1]))
  })
  vi.stubGlobal('fetch', fetchMock)
  return fetchMock
}

const nodeLabels = (wrapper: ReturnType<typeof mount>) =>
  wrapper.findAll('svg g.graph-node text.graph-node__label').map((label) => label.text())

afterEach(() => {
  vi.unstubAllGlobals()
  document.body.innerHTML = ''
})

describe('TermRelationshipExplorer', () => {
  it('renders an isolated published root as one labelled node, not a failure', async () => {
    stubGraphApi(() => json(graphResponse(5, [term(5, true)])))
    const wrapper = mount(TermRelationshipExplorer, {
      props: { termId: 5 },
      attachTo: document.body,
    })
    await flushPromises()

    expect(wrapper.find('[role="alert"]').exists()).toBe(false)
    expect(wrapper.text()).toContain('No published relationships to display.')
    expect(nodeLabels(wrapper)).toEqual(['Term 5'])
    expect(wrapper.findAll('svg g.graph-node--root')).toHaveLength(1)
    expect(wrapper.findAll('svg path.graph-edge')).toHaveLength(0)
    expect(wrapper.findAll('svg g.graph-hub-slot')).toHaveLength(0)
    expect(wrapper.get('.graph-selection').text()).toContain('Term 5')
    expect(wrapper.get('.graph-selection a').attributes('href')).toBe('#business-terms/5')
    wrapper.unmount()
  })

  it('renders incoming and outgoing relationships between returned nodes', async () => {
    stubGraphApi(() =>
      json(
        graphResponse(
          1,
          [term(1, true), term(2), term(3)],
          [relationship(10, 1, 2), relationship(11, 3, 1)],
        ),
      ),
    )
    const wrapper = mount(TermRelationshipExplorer, {
      props: { termId: 1 },
      attachTo: document.body,
    })
    await flushPromises()

    expect(nodeLabels(wrapper).sort()).toEqual(['Term 1', 'Term 2', 'Term 3'])
    expect(wrapper.findAll('svg path.graph-edge')).toHaveLength(2)
    expect(wrapper.text()).not.toContain('No published relationships to display.')
    wrapper.unmount()
  })

  it('draws mixed criticality as separate arrows and exposes both designations in the list', async () => {
    stubGraphApi(() =>
      json(
        graphResponse(
          1,
          [term(1, true), term(2), term(3)],
          [{ ...relationship(10, 2, 1), is_critical: true }, relationship(11, 3, 1)],
        ),
      ),
    )
    const wrapper = mount(TermRelationshipExplorer, {
      props: { termId: 1 },
      attachTo: document.body,
    })
    await flushPromises()

    expect(wrapper.findAll('path.graph-edge')).toHaveLength(2)
    expect(wrapper.find('g.graph-hub-slot').exists()).toBe(false)
    expect(wrapper.get('path.graph-edge.is-critical').attributes('marker-end')).toContain(
      'critical',
    )
    expect(wrapper.get('.graph-predicate--critical').text()).toBe('Critical')
    expect(wrapper.get('.graph-predicate--neutral').text()).toBe('Not designated critical')
    await wrapper.get('button.graph-view-toggle').trigger('click')
    expect(wrapper.get('.graph-list').text()).toContain('Not designated critical')
    expect(wrapper.get('.graph-list').text()).toContain('Critical')
    wrapper.unmount()
  })

  it('keeps the root visible with a filter notice when filters remove every edge', async () => {
    stubGraphApi(() => json(graphResponse(1, [term(1, true), term(2)], [relationship(10, 1, 2)])))
    const wrapper = mount(TermRelationshipExplorer, {
      props: { termId: 1 },
      attachTo: document.body,
    })

    await flushPromises()
    await wrapper.get('.graph-side input[type="checkbox"]').setValue(false)
    await flushPromises()

    expect(wrapper.text()).toContain('No relationships match the current filters.')
    expect(wrapper.text()).not.toContain('No published relationships to display.')
    expect(nodeLabels(wrapper)).toEqual(['Term 1'])
    expect(wrapper.findAll('svg path.graph-edge')).toHaveLength(0)
    wrapper.unmount()
  })

  it('colors published concept kinds and filters incoming/outgoing counterparts in graph and list views', async () => {
    const fetchMock = stubGraphApi(() =>
      json(
        graphResponse(
          1,
          [
            { ...term(1, true), kind: 'business_object' },
            { ...term(2), kind: 'business_attribute' },
            { ...term(3), glossary_id: 2, glossary_name: 'Non-Life Products' },
            { ...term(4), glossary_id: 3, glossary_name: 'Savings & Banking' },
            { ...term(5), glossary_id: 4, glossary_name: 'Indirect only' },
          ],
          [
            relationship(1, 1, 2),
            relationship(2, 1, 3),
            relationship(3, 4, 1),
            relationship(4, 3, 5),
          ],
        ),
      ),
    )
    const wrapper = mount(TermRelationshipExplorer, {
      props: { termId: 1 },
      attachTo: document.body,
    })
    await flushPromises()
    const options = wrapper.findAll('.graph-glossaries label')
    expect(options.map((label) => label.text())).toEqual([
      'Glossary (1)',
      'Non-Life Products (1)',
      'Savings & Banking (1)',
    ])
    // Concept kind chooses the palette independently of Collection ownership.
    const color = (id: number) =>
      wrapper
        .get<SVGGElement>(`g.graph-node[data-term-id="${id}"]`)
        .element.style.getPropertyValue('--graph-entity-color')
    expect(color(1)).toBe(entityVisualTokens('business_layer').color)
    expect(color(2)).toBe(color(1))
    expect(color(3)).toBe(entityVisualTokens('business_term').color)
    expect(color(4)).toBe(color(3))
    expect(wrapper.get('[data-term-id="1"] svg').attributes('data-entity-icon')).toBe('box')
    expect(wrapper.get('[data-term-id="2"] svg').attributes('data-entity-icon')).toBe('list-filter')

    await options[1].get('input').setValue(false)
    expect(nodeLabels(wrapper).sort()).toEqual(['Term 1', 'Term 2', 'Term 4'])
    expect(wrapper.findAll('.graph-glossaries label')).toHaveLength(3)
    await wrapper.get('#graph-direction').setValue('outgoing')
    expect(nodeLabels(wrapper).sort()).toEqual(['Term 1', 'Term 2'])
    const toggleView = wrapper.get('.graph-view-toggle')
    await toggleView.trigger('click')
    expect(wrapper.get('.graph-list').text()).not.toContain('Term 4')
    await wrapper.get('.marketplace-filter-panel__heading button').trigger('click')
    expect(wrapper.get('.graph-list').text()).toContain('Term 4')
    await toggleView.trigger('click')
    expect(color(3)).toBe(color(4))
    expect(fetchMock).toHaveBeenCalledTimes(1)

    await wrapper.setProps({ termId: 2 })
    await flushPromises()
    expect(
      wrapper
        .findAll('.graph-glossaries input')
        .every((input) => (input.element as HTMLInputElement).checked),
    ).toBe(true)
    wrapper.unmount()
  })
  it('shows a load failure with a working retry', async () => {
    let calls = 0
    const fetchMock = stubGraphApi(() =>
      ++calls === 1 ? json({ detail: 'boom' }, 500) : json(graphResponse(5, [term(5, true)])),
    )
    const wrapper = mount(TermRelationshipExplorer, {
      props: { termId: 5 },
      attachTo: document.body,
    })
    await flushPromises()

    expect(wrapper.get('[role="alert"]').text()).toContain(
      'The relationship graph could not be loaded.',
    )
    expect(wrapper.get('[role="alert"]').text()).toContain('Loading is incomplete')
    await wrapper.get('.graph-state button').trigger('click')
    await flushPromises()

    expect(fetchMock).toHaveBeenCalledTimes(2)
    expect(wrapper.find('[role="alert"]').exists()).toBe(false)
    expect(nodeLabels(wrapper)).toEqual(['Term 5'])
    wrapper.unmount()
  })

  it('explains the published-only policy instead of offering a retry for an unavailable root', async () => {
    stubGraphApi(() => json({ detail: 'Business term not found' }, 404))
    const wrapper = mount(TermRelationshipExplorer, {
      props: { termId: 9 },
      attachTo: document.body,
    })
    await flushPromises()

    expect(wrapper.find('[role="alert"]').exists()).toBe(false)
    expect(wrapper.get('.graph-state').text()).toContain('only shows published business terms')
    expect(wrapper.find('.graph-state button').exists()).toBe(false)
    wrapper.unmount()
  })

  it('ignores a stale response after navigating to another term', async () => {
    let releaseFirst: (response: Response) => void = () => undefined
    stubGraphApi((termId) =>
      termId === 1
        ? new Promise<Response>((resolve) => {
            releaseFirst = resolve
          })
        : json(graphResponse(2, [term(2, true)])),
    )
    const wrapper = mount(TermRelationshipExplorer, {
      props: { termId: 1 },
      attachTo: document.body,
    })
    await wrapper.setProps({ termId: 2 })
    await flushPromises()
    releaseFirst(json(graphResponse(1, [term(1, true), term(3)], [relationship(10, 1, 3)])))
    await flushPromises()

    expect(nodeLabels(wrapper)).toEqual(['Term 2'])
    wrapper.unmount()
  })

  it('expands a term without new neighbours harmlessly and can collapse it while keeping the root', async () => {
    stubGraphApi((termId) =>
      termId === 1
        ? json(graphResponse(1, [term(1, true), term(2)], [relationship(10, 1, 2)]))
        : json(graphResponse(2, [term(2, true), term(1)], [relationship(10, 1, 2)])),
    )
    const wrapper = mount(TermRelationshipExplorer, {
      props: { termId: 1 },
      attachTo: document.body,
    })
    await flushPromises()

    await wrapper.get('svg g.graph-node[data-term-id="2"]').trigger('click')
    await wrapper.get('.graph-selection__actions button').trigger('click')
    await flushPromises()
    expect(nodeLabels(wrapper).sort()).toEqual(['Term 1', 'Term 2'])
    expect(wrapper.findAll('svg g.graph-node--root')).toHaveLength(1)

    const collapse = wrapper
      .findAll('.graph-selection__actions button')
      .find((button) => button.text() === 'Collapse')
    expect(collapse).toBeDefined()
    await collapse!.trigger('click')
    expect(nodeLabels(wrapper).sort()).toEqual(['Term 1', 'Term 2'])
    wrapper.unmount()
  })

  it('does not duplicate SVG content when reopened', async () => {
    stubGraphApi(() => json(graphResponse(5, [term(5, true)])))
    const first = mount(TermRelationshipExplorer, { props: { termId: 5 }, attachTo: document.body })
    await flushPromises()
    first.unmount()
    const second = mount(TermRelationshipExplorer, {
      props: { termId: 5 },
      attachTo: document.body,
    })
    await flushPromises()

    expect(document.querySelectorAll('svg.relationship-graph__svg')).toHaveLength(1)
    expect(second.findAll('svg g.graph-viewport')).toHaveLength(1)
    expect(nodeLabels(second)).toEqual(['Term 5'])
    second.unmount()
  })

  const glossaryResponse = {
    mode: 'glossary_model',
    glossary_id: 1,
    root_id: null,
    nodes: [
      { ...term(1), belongs_to_selected_glossary: true, is_external_context: false },
      { ...term(2), belongs_to_selected_glossary: true, is_external_context: false },
      {
        ...term(3),
        glossary_id: 2,
        glossary_name: 'Other glossary',
        belongs_to_selected_glossary: false,
        is_external_context: true,
      },
    ],
    edges: [relationship(10, 2, 3)],
    total_nodes: 3,
    total_edges: 1,
    page_size: 200,
    truncation: { truncated: false, reasons: [], next_cursor: null },
  }

  it('renders isolated glossary terms with no selected root and distinguishes external context', async () => {
    vi.stubGlobal(
      'fetch',
      vi.fn(async () => json(glossaryResponse)),
    )
    const wrapper = mount(TermRelationshipExplorer, {
      props: { glossaryId: 1 },
      attachTo: document.body,
    })
    await flushPromises()
    expect(nodeLabels(wrapper)).toEqual(['Term 1', 'Term 2', 'Term 3'])
    expect(wrapper.find('.graph-selection').exists()).toBe(false)
    expect(wrapper.findAll('svg g.graph-node--root')).toHaveLength(0)
    expect(wrapper.findAll('svg g.graph-node--external')).toHaveLength(1)
    expect(wrapper.text()).toContain('Loading complete: 3 terms and 1 relationships.')
    await wrapper.get('svg g.graph-node[data-term-id="3"]').trigger('click')
    expect(wrapper.get('.graph-selection').text()).toContain('External context')
    expect(
      wrapper.findAll('button').some((button) => button.text() === 'Expand relationships'),
    ).toBe(false)
    await wrapper.get('.graph-side input[type="checkbox"]').setValue(false)
    await flushPromises()
    expect(nodeLabels(wrapper)).toEqual(['Term 1', 'Term 2'])
    wrapper.unmount()
  })

  it('accumulates pages without rendering partial content and offers retry for a failed continuation', async () => {
    let finishPage: (response: Response) => void = () => undefined
    const fetchMock = vi
      .fn()
      .mockResolvedValueOnce(
        json({
          ...glossaryResponse,
          nodes: [glossaryResponse.nodes[0]],
          edges: [],
          truncation: { truncated: true, reasons: ['node_limit'], next_cursor: 'next' },
        }),
      )
      .mockImplementationOnce(
        () =>
          new Promise<Response>((resolve) => {
            finishPage = resolve
          }),
      )
      .mockResolvedValueOnce(json(glossaryResponse))
    vi.stubGlobal('fetch', fetchMock)
    const wrapper = mount(TermRelationshipExplorer, {
      props: { glossaryId: 1 },
      attachTo: document.body,
    })
    await flushPromises()
    expect(wrapper.get('.graph-state').text()).toContain('1 terms and 0 relationships received')
    expect(wrapper.find('svg.relationship-graph__svg').exists()).toBe(false)
    finishPage(json({ detail: 'Page unavailable' }, 404))
    await flushPromises()
    expect(wrapper.get('[role="alert"]').text()).toContain('Loading is incomplete')
    expect(wrapper.text()).not.toContain('Loading complete')
    await wrapper.get('.graph-state button').trigger('click')
    await flushPromises()
    expect(nodeLabels(wrapper)).toEqual(['Term 1', 'Term 2', 'Term 3'])
    expect(wrapper.text()).toContain('Loading complete')
    wrapper.unmount()
  })

  it('switches between explicit scopes, aborts stale requests and clears previous nodes', async () => {
    let releaseOld: (response: Response) => void = () => undefined
    const fetchMock = vi.fn((input: RequestInfo | URL, _init?: RequestInit) => {
      if (String(input).includes('/glossaries/'))
        return new Promise<Response>((resolve) => {
          releaseOld = resolve
        })
      return Promise.resolve(json(graphResponse(4, [term(4, true)])))
    })
    vi.stubGlobal('fetch', fetchMock)
    const wrapper = mount(TermRelationshipExplorer, {
      props: { glossaryId: 1 },
      attachTo: document.body,
    })
    const oldSignal = fetchMock.mock.calls[0]?.[1]?.signal
    await wrapper.setProps({ glossaryId: undefined, termId: 4 })
    await flushPromises()
    expect(oldSignal?.aborted).toBe(true)
    expect(fetchMock.mock.calls[1]?.[0]).toContain('/business-terms/4/graph?depth=3')
    releaseOld(json(glossaryResponse))
    await flushPromises()
    expect(nodeLabels(wrapper)).toEqual(['Term 4'])
    expect(wrapper.get('.graph-selection').text()).toContain('Term 4')
    await wrapper.setProps({ glossaryId: 1, termId: undefined })
    expect(nodeLabels(wrapper)).toEqual([])
    expect(wrapper.find('.graph-selection').exists()).toBe(false)
    expect(fetchMock.mock.calls[2]?.[0]).toContain('/glossaries/1/graph')
    releaseOld(json(glossaryResponse))
    await flushPromises()
    expect(nodeLabels(wrapper)).toEqual(['Term 1', 'Term 2', 'Term 3'])
    expect(wrapper.find('.graph-selection').exists()).toBe(false)
    wrapper.unmount()
    expect(fetchMock.mock.calls[2]?.[1]?.signal?.aborted).toBe(true)
  })
  it('budgets loading and canvas from the same document anchor without reacting to scrolling', async () => {
    // Loading should reserve the eventual workspace and ordinary document scrolling must not shrink it.
    let finish!: (response: Response) => void
    stubGraphApi(
      () =>
        new Promise<Response>((resolve) => {
          finish = resolve
        }),
    )
    vi.stubGlobal('innerHeight', 900)
    vi.stubGlobal('scrollY', 200)
    const original = HTMLElement.prototype.getBoundingClientRect
    const bounds = vi
      .spyOn(HTMLElement.prototype, 'getBoundingClientRect')
      .mockImplementation(function (this: HTMLElement) {
        return this.classList.contains('graph-stage')
          ? new DOMRect(0, 600 - window.scrollY, 1000, 400)
          : original.call(this)
      })
    const wrapper = mount(TermRelationshipExplorer, {
      props: { termId: 5 },
      attachTo: document.body,
    })
    await flushPromises()
    const stage = wrapper.get<HTMLElement>('.graph-stage')
    expect(stage.element.style.getPropertyValue('--relationship-workspace-available-height')).toBe(
      '284px',
    )
    expect(stage.classes()).toContain('graph-stage--canvas')
    vi.stubGlobal('scrollY', 400)
    window.dispatchEvent(new Event('scroll'))
    expect(stage.element.style.getPropertyValue('--relationship-workspace-available-height')).toBe(
      '284px',
    )
    vi.stubGlobal('innerHeight', 1080)
    window.dispatchEvent(new Event('resize'))
    await new Promise((resolve) => setTimeout(resolve, 35))
    expect(stage.element.style.getPropertyValue('--relationship-workspace-available-height')).toBe(
      '464px',
    )
    finish(json(graphResponse(5, [term(5, true)])))
    await flushPromises()
    expect(stage.classes()).toContain('graph-stage--canvas')
    expect(nodeLabels(wrapper)).toEqual(['Term 5'])
    wrapper.unmount()
    bounds.mockRestore()
  })
})
