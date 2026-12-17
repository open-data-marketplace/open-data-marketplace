import { flushPromises, mount } from '@vue/test-utils'
import { afterEach, beforeEach, expect, it, vi } from 'vitest'
import DeveloperMcpReference from './DeveloperMcpReference.vue'
import { getMcpReference } from '../../services/externalAgents'
import type { McpReference } from '../../services/generated/mcp_reference'

vi.mock('../../services/externalAgents', () => ({ getMcpReference: vi.fn() }))
const permission = {
  name: 'data_product_search',
  label: 'Search Products',
  description: 'Read visible Products',
  available: true,
  business_area: 'Data Products',
  action: 'read' as const,
  required_permissions: ['data_product_search'],
  scope_policy: 'Exact assigned domain',
  confirmation: 'No mutation confirmation required.',
}
function fixture(): McpReference {
  // A future registry entry proves the portal has no independently maintained tool allowlist.
  return {
    endpoint: '/mcp/',
    groups: [{ label: 'Data Products', permissions: [permission] }],
    tools: [
      {
        name: 'data_product_search',
        description: 'Search registered Products',
        input_schema: {
          type: 'object',
          properties: {
            input: {
              type: 'object',
              properties: { query: { type: 'string' } },
              required: ['query'],
            },
          },
          required: ['input'],
        },
        output_schema: { type: 'object', examples: [{ matched: [] }] },
        annotations: { readOnlyHint: true },
        permissions: [permission],
        supported_callers: ['human', 'external_agent'],
      },
      {
        name: 'future_registered_read',
        description: 'Human-only until explicitly reviewed',
        input_schema: { type: 'object', properties: {} },
        permissions: [],
        supported_callers: ['human'],
      },
    ],
  }
}
beforeEach(() => {
  vi.mocked(getMcpReference).mockResolvedValue(fixture())
})
afterEach(() => {
  vi.resetAllMocks()
  vi.unstubAllGlobals()
})
it('renders registered schemas and caller/scope facts without invoking a tool', async () => {
  const fetch = vi.fn()
  vi.stubGlobal('fetch', fetch)
  const page = mount(DeveloperMcpReference)
  await flushPromises()
  expect(page.text()).toContain('Exact assigned domain')
  expect(page.text()).toContain('future_registered_read')
  expect(page.text()).toContain('Application tokens cannot authenticate as agents')
  expect(page.get('article').text()).toContain('REPLACE_WITH_VALUE')
  expect(fetch).not.toHaveBeenCalled()
  page.unmount()
})
it('filters independent availability and retains a readable empty state', async () => {
  const page = mount(DeveloperMcpReference)
  await flushPromises()
  await page.get('input[type="checkbox"]').setValue(true)
  expect(page.get('nav').text()).not.toContain('future_registered_read')
  await page.get('input[type="search"]').setValue('nothing matches')
  expect(page.get('nav').text()).toContain('No tools match')
  expect(page.find('article').exists()).toBe(false)
  page.unmount()
})
it('shows only server-declared structured response examples', async () => {
  const page = mount(DeveloperMcpReference)
  await flushPromises()
  const example = page.findAll('details').find((item) => item.text().includes('Response example'))!
  expect(JSON.parse(example.get('pre code').text())).toEqual({ matched: [] })
  await page.get('input[type="search"]').setValue('future_registered_read')
  expect(page.get('article').text()).not.toContain('Response example')
  page.unmount()
})
it('selects and copies a registered JSON-RPC example without sending it', async () => {
  const writeText = vi.fn()
  vi.stubGlobal('navigator', { clipboard: { writeText } })
  const page = mount(DeveloperMcpReference)
  await flushPromises()
  const button = page.findAll('button').find((item) => item.text() === 'Copy MCP request')!
  await button.trigger('click')
  await flushPromises()
  const request = JSON.parse(writeText.mock.calls[0][0])
  expect(request.method).toBe('tools/call')
  expect(request.params.name).toBe('data_product_search')
  expect(request.params.arguments.input.query).toBe('REPLACE_WITH_VALUE')
  expect(getMcpReference).toHaveBeenCalledOnce()
  page.unmount()
})
it('recovers after reference loading fails', async () => {
  vi.mocked(getMcpReference).mockRejectedValueOnce(new Error('Unavailable'))
  const page = mount(DeveloperMcpReference)
  await flushPromises()
  expect(page.get('[role="alert"]').text()).toContain('could not be loaded')
  await page.get('[role="alert"] button').trigger('click')
  await flushPromises()
  expect(page.find('[role="alert"]').exists()).toBe(false)
  expect(page.find('article').exists()).toBe(true)
  page.unmount()
})
