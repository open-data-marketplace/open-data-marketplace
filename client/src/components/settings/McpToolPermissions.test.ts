import { flushPromises, mount } from '@vue/test-utils'
import { beforeEach, afterEach, describe, expect, it, vi } from 'vitest'
import { defineComponent, ref } from 'vue'
import McpToolPermissions from './McpToolPermissions.vue'
import type { AgentToolOption } from '../../services/generated/agent_tool_option'

const tools: AgentToolOption[] = [
  {
    name: 'catalog_search',
    label: 'Search marketplace',
    description: 'Find eligible metadata',
    available: true,
    category: 'discovery',
    permission_type: 'read',
    scope: 'all_domains',
  },
  {
    name: 'term_get',
    label: 'Get business term',
    description: 'Retrieve an authorized definition',
    available: true,
    category: 'discovery',
    permission_type: 'read',
    scope: 'restricted',
  },
  {
    name: 'quality_checks',
    label: 'List checks',
    description: 'Configured quality checks',
    available: true,
    category: 'quality',
    permission_type: 'read',
    scope: 'assigned_domain',
  },
  {
    name: 'issue_action',
    label: 'Create request',
    description: 'Prepare a governed request',
    available: true,
    category: 'workflows',
    permission_type: 'action',
    scope: 'assigned_domain',
    restrictions: ['No access is provisioned'],
    required_permissions: ['issue_action'],
  },
  {
    name: 'private_issue',
    label: 'Read private issue',
    description: 'Human session required',
    available: false,
    category: 'workflows',
    permission_type: 'read',
    scope: 'restricted',
  },
  {
    name: 'enterprise',
    label: 'Enterprise authority',
    description: 'Additional analytical grant',
    available: true,
    category: 'governance',
    permission_type: 'capability',
    scope: 'enterprise',
  },
  {
    name: 'future_tool',
    label: 'Unreviewed tool',
    description: 'Awaiting metadata',
    available: false,
  },
]
let wrapper: ReturnType<typeof mount>
function render(initial: string[] = []) {
  // The real parent v-model owns selections while this component changes only its filtered view.
  const Host = defineComponent({
    components: { McpToolPermissions },
    props: { disabled: Boolean },
    setup: () => ({ values: ref(initial), tools }),
    template:
      '<McpToolPermissions v-model="values" :tools="tools" prefix="test" :disabled="disabled" />',
  })
  wrapper = mount(Host, { attachTo: document.body })
  return wrapper
}
function values() {
  return wrapper.getComponent(McpToolPermissions).props('modelValue')
}
function button(text: string) {
  return wrapper.findAll('button').find((item) => item.text() === text)!
}
beforeEach(() => {
  HTMLDialogElement.prototype.showModal = vi.fn()
  HTMLDialogElement.prototype.close = vi.fn()
})
afterEach(() => {
  wrapper?.unmount()
  document.body.innerHTML = ''
})

describe('compact MCP permissions', () => {
  it('shows every row once, actual counts, default deny and a neutral unknown fallback', () => {
    render(['catalog_search'])
    expect(wrapper.findAll('.mcp-tool-row')).toHaveLength(7)
    expect(wrapper.findAll('input[id="test-catalog_search"]')).toHaveLength(1)
    expect(wrapper.get('.mcp-tools-count').text()).toBe('1 of 5 enabled')
    expect(wrapper.get('#test-catalog_search').element).toHaveProperty('checked', true)
    expect(wrapper.get('#test-future_tool').element).toHaveProperty('disabled', true)
    expect(wrapper.get('#test-private_issue').element).toHaveProperty('disabled', true)
    expect(wrapper.text()).toContain('Other tools')
    expect(wrapper.findAll('.mcp-tool-row')[6].text()).toContain('UNCLASSIFIED')
    expect(wrapper.findAll('.mcp-tool-row')[6].text()).not.toContain('READ')
    expect(
      wrapper
        .findAll('.mcp-tool-row')
        .every((row) => !row.text().includes('Find eligible metadata')),
    ).toBe(true)
  })

  it.each(['MARKETPLACE', 'catalog_search', 'eligible metadata', 'DISCOVERY', 'All domains'])(
    'searches local labels, IDs, descriptions, groups and metadata: %s',
    async (query) => {
      render()
      const search = wrapper.get('input[type="search"]')
      ;(search.element as HTMLInputElement).focus()
      await search.setValue(query)
      expect(wrapper.find('#test-catalog_search').exists()).toBe(true)
      expect(document.activeElement).toBe(search.element)
    },
  )

  it('combines category, search and state without losing the pending draft; clears empty filters', async () => {
    render(['catalog_search'])
    await wrapper.get('#test-term_get').setValue(true)
    await button('Enabled 2').trigger('click')
    await wrapper.get('input[type="search"]').setValue('term')
    expect(wrapper.findAll('.mcp-tool-row')).toHaveLength(1)
    await button('Data quality 0/1').trigger('click')
    expect(wrapper.text()).toContain('No MCP tools match your search.')
    await button('Clear filters').trigger('click')
    expect(values()).toEqual(['catalog_search', 'term_get'])
    expect(wrapper.findAll('.mcp-tool-row')).toHaveLength(7)
    await button('Disabled 5').trigger('click')
    expect(wrapper.find('#test-catalog_search').exists()).toBe(false)
    expect(wrapper.find('#test-quality_checks').exists()).toBe(true)
  })

  it('bulk selection uses the full category despite hidden rows and preserves other categories', async () => {
    render(['catalog_search', 'quality_checks'])
    const bulk = wrapper.findAll('.mcp-bulk input')[0]
    expect(bulk.element).toHaveProperty('indeterminate', true)
    await wrapper.get('input[type="search"]').setValue('marketplace')
    await wrapper.get('.mcp-bulk input').setValue(true)
    expect(values()).toEqual(['catalog_search', 'quality_checks', 'term_get'])
    await wrapper.get('.mcp-bulk input').setValue(false)
    expect(values()).toEqual(['quality_checks'])
  })

  it('requires explicit review before bulk enabling actions, and never adds unavailable tools', async () => {
    render()
    await button('Issues & workflows 0/2').trigger('click')
    await wrapper.get('.mcp-bulk input').setValue(true)
    await flushPromises()
    expect(values()).toEqual([])
    const confirmation = document.querySelector('.marketplace-confirmation-dialog')!
    expect(confirmation.textContent).toContain('1 action permissions')
    ;(confirmation.querySelector('.button-primary') as HTMLButtonElement).click()
    await flushPromises()
    expect(values()).toEqual(['issue_action'])
    expect(wrapper.get('#test-private_issue').element).toHaveProperty('checked', false)
  })

  it('opens details without selecting and closes on Escape with focus restored', async () => {
    render()
    const info = wrapper.get('button[aria-label="View Create request details"]')
    await info.trigger('click')
    await flushPromises()
    expect(values()).toEqual([])
    const detail = wrapper.get('[aria-label="MCP tool permissions"]').element
    expect(detail).toBeTruthy()
    expect(wrapper.get('.mcp-tool-details').text()).toContain('No access is provisioned')
    expect(wrapper.get('.mcp-tool-details').text()).toContain('issue_action')
    await wrapper.get('.mcp-tool-details').trigger('keydown', { key: 'Escape' })
    expect(wrapper.find('.mcp-tool-details').exists()).toBe(false)
    expect(document.activeElement).toBe(info.element)
  })

  it('reviews grouped draft selections and broad/unclassified scopes without saving', async () => {
    render(['catalog_search', 'issue_action', 'enterprise', 'saved_unknown'])
    await button('Review permissions').trigger('click')
    expect(wrapper.get('.mcp-review').text()).toContain('Discovery')
    expect(wrapper.get('.mcp-review').text()).toContain('ACTION')
    expect(wrapper.get('.mcp-review').text()).toContain('Enterprise')
    expect(wrapper.get('.mcp-review').text()).toContain('UNCLASSIFIED')
    expect(wrapper.get('.mcp-review').text()).toContain('saved_unknown')
    expect(values()).toEqual(['catalog_search', 'issue_action', 'enterprise', 'saved_unknown'])
    await wrapper.get('.mcp-review').trigger('keydown', { key: 'Escape' })
    expect(wrapper.find('.mcp-review').exists()).toBe(false)
  })

  it('honors the pending-save disabled state on every grant change', async () => {
    render()
    await wrapper.setProps({ disabled: true })
    expect(
      wrapper
        .findAll('input[type="checkbox"]')
        .every((input) => (input.element as HTMLInputElement).disabled),
    ).toBe(true)
    expect(values()).toEqual([])
  })
})

it('cancelling a bulk action does not leave a misleading checked category', async () => {
  // The category control must still represent the unmodified draft after declining additional authority.
  render()
  await button('Issues & workflows 0/2').trigger('click')
  await wrapper.get('.mcp-bulk input').setValue(true)
  await flushPromises()
  ;(
    document.querySelector(
      '.marketplace-confirmation-dialog .button-secondary',
    ) as HTMLButtonElement
  ).click()
  await flushPromises()
  expect(values()).toEqual([])
  expect(wrapper.get('.mcp-bulk input').element).toHaveProperty('checked', false)
})
