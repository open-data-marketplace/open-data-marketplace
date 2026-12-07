import { flushPromises, mount } from '@vue/test-utils'
import { describe, expect, it, vi } from 'vitest'
import type { ApplicationDomain } from '../../services/applicationDomains'
import type { ApplicationDomainNodeData } from './applicationDomainNode'
import ApplicationDomainExplorer from './ApplicationDomainExplorer.vue'

vi.mock('elkjs/lib/elk-api.js', () => ({
  default: class {
    async layout(graph: {
      children: { id: string; width: number; height: number }[]
      edges: { id: string; sources: string[]; targets: string[] }[]
    }) {
      return {
        children: graph.children.map((node, index) => ({ ...node, x: index * 300, y: 0 })),
        edges: graph.edges,
      }
    }
  },
}))

vi.mock('@vue-flow/core', async (importOriginal) => {
  const vue = await import('vue')
  const original = await importOriginal<typeof import('@vue-flow/core')>()
  return {
    ...original,
    VueFlow: vue.defineComponent({
      props: { nodes: { type: Array, default: () => [] } },
      setup(props) {
        return () =>
          vue.h(
            'div',
            { class: 'vue-flow-test-surface' },
            (props.nodes as { id: string; data: ApplicationDomainNodeData }[])
              .filter((node) => node.id.startsWith('domain:'))
              .map((node) =>
                vue.h(
                  'div',
                  {
                    key: node.id,
                    class: 'test-domain-node',
                    'data-source-count': node.data.sourceSystemCount,
                  },
                  [
                    vue.h(
                      'button',
                      {
                        'aria-label': `Select ${node.data.domain.name}`,
                        onClick: node.data.onSelect,
                      },
                      node.data.domain.name,
                    ),
                    node.data.hasChildren
                      ? vue.h(
                          'button',
                          {
                            'aria-label': `Toggle ${node.data.domain.name}`,
                            'aria-expanded': node.data.expanded,
                            onClick: node.data.onToggle,
                          },
                          node.data.expanded ? 'Collapse' : 'Expand',
                        )
                      : null,
                  ],
                ),
              ),
          )
      },
    }),
  }
})

const domains: ApplicationDomain[] = [
  {
    id: 1,
    name: 'Insurance',
    description: 'Insurance business',
    application_domain_owner_id: 1,
    parent_application_domain_id: null,
  },
  {
    id: 2,
    name: 'Life',
    description: 'Life and pensions',
    application_domain_owner_id: 1,
    parent_application_domain_id: 1,
  },
  {
    id: 3,
    name: 'Policy Services',
    description: 'Policy administration',
    application_domain_owner_id: 2,
    parent_application_domain_id: 2,
  },
  {
    id: 4,
    name: 'Banking',
    description: 'Banking',
    application_domain_owner_id: 2,
    parent_application_domain_id: null,
  },
]

function mountExplorer(search = '') {
  return mount(ApplicationDomainExplorer, {
    props: {
      domains,
      ownerNames: new Map([
        [1, 'Alice Example'],
        [2, 'Bob Example'],
      ]),
      sourceSystems: [],
      sourcesUnavailable: false,
      currentUser: {
        id: 1,
        username: 'alice',
        firstname: 'Alice',
        lastname: 'Example',
        email: 'alice@example.test',
        is_disabled: false,
        roles_and_responsibilities: [],
        role: 'admin',
      },
      selectedDomainId: 1,
      search,
      ownerFilter: 'all',
      deletingId: null,
    },
  })
}

describe('application-domain map', () => {
  it('uses public association totals without requiring private source-system records', async () => {
    const wrapper = mountExplorer()
    await wrapper.setProps({
      currentUser: undefined,
      domains: domains.map((domain) => ({
        ...domain,
        source_system_count: domain.id === 1 ? 7 : 0,
      })),
    })
    await flushPromises()
    // Both map cards and the selected summary must use the public aggregate.
    expect(
      wrapper
        .get('[aria-label="Select Insurance"]')
        .element.parentElement?.getAttribute('data-source-count'),
    ).toBe('7')
    expect(wrapper.get('.application-domain-details__metric strong').text()).toBe('7')
    expect(wrapper.get('.application-domain-details').text()).toContain(
      'Related source systems (7)',
    )
    expect(wrapper.text()).not.toContain('No source systems are assigned')
    wrapper.unmount()
  })

  it('shows children only while their parent branch is expanded', async () => {
    const wrapper = mountExplorer()
    await flushPromises()
    expect(wrapper.findAll('.test-domain-node').map((node) => node.text())).toEqual([
      'Banking',
      'InsuranceCollapse',
      'LifeCollapse',
      'Policy Services',
    ])

    await wrapper.get('[aria-label="Toggle Insurance"]').trigger('click')
    await flushPromises()
    expect(wrapper.findAll('.test-domain-node').map((node) => node.text())).toEqual([
      'Banking',
      'InsuranceExpand',
    ])

    wrapper.vm.expandAll()
    await flushPromises()
    expect(wrapper.findAll('.test-domain-node')).toHaveLength(4)
    wrapper.unmount()
  })

  it('keeps the ancestor path for a deeply nested search match and updates selection', async () => {
    const wrapper = mountExplorer('policy')
    await flushPromises()
    expect(wrapper.findAll('.test-domain-node').map((node) => node.text())).toEqual([
      'InsuranceCollapse',
      'LifeCollapse',
      'Policy Services',
    ])
    await wrapper.get('[aria-label="Select Policy Services"]').trigger('click')
    expect(wrapper.emitted('selectDomain')).toEqual([[3]])
    wrapper.unmount()
  })
})
