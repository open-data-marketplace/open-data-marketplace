import { flushPromises, mount } from '@vue/test-utils'
import { afterEach, describe, expect, it, vi } from 'vitest'
import DeveloperApiReference from './DeveloperApiReference.vue'
import { fetchReferenceContract, scopedOpenApi } from '../../services/developerApiReference'

const schema = {
  openapi: '3.1.0',
  info: { version: '1' },
  paths: {
    '/application/data-products': {
      get: {
        operationId: 'list_products',
        parameters: [
          { name: 'offset', in: 'query', schema: { type: 'integer', default: 0 } },
          { name: 'marketplace_session', in: 'cookie', schema: { type: 'string' } },
        ],
        responses: {
          200: {
            description: 'OK',
            content: {
              'application/json': { schema: { $ref: '#/components/schemas/ProductPage' } },
            },
          },
        },
      },
    },
    '/admin/external-applications': { get: { operationId: 'admin_list' } },
    '/design-imports': { post: { operationId: 'legacy_submit', responses: {} } },
  },
  components: {
    schemas: {
      ProductPage: {
        type: 'object',
        required: ['domain_id'],
        properties: { domain_id: { type: 'integer' } },
      },
      AdminPayload: { type: 'object' },
    },
  },
}

afterEach(() => vi.unstubAllGlobals())

describe('Developer API reference', () => {
  it('derives parameters and examples from the contract and searches titles, paths and methods', async () => {
    // The reference presents the integration-facing metadata and ignores browser session parameters.
    vi.stubGlobal(
      'fetch',
      vi.fn(async () => Response.json(schema)),
    )
    const page = mount(DeveloperApiReference)
    await flushPromises()
    expect(page.get('table').text()).toContain('offset')
    expect(page.get('table').text()).not.toContain('marketplace_session')
    expect(page.get('[data-reference-request]').text()).toContain('--data-urlencode "offset=0"')
    expect(JSON.parse(page.get('[data-reference-response]').text())).toEqual({ domain_id: 12 })
    await page.get('input').setValue('post catalog-scan-jobs')
    const match = page.get('a')
    expect(match.attributes('href')).toContain('operation=queue-catalog-scan')
    await match.trigger('click')
    expect(page.emitted('select')).toEqual([['queue-catalog-scan']])
    await page.get('input').setValue('unmatched')
    expect(page.text()).toContain('No matching endpoints.')
    page.unmount()
  })

  it('retries a failed contract request and reports operations missing from a deployed version', async () => {
    // An older or temporarily unavailable deployment does not produce fake schemas or examples.
    const fetcher = vi
      .fn()
      .mockResolvedValueOnce(new Response(null, { status: 503 }))
      .mockImplementationOnce(async () => Response.json(schema))
    vi.stubGlobal('fetch', fetcher)
    const page = mount(DeveloperApiReference, { props: { operationId: 'get-product' } })
    await flushPromises()
    expect(page.get('[role="alert"]').text()).toContain('could not be loaded')
    await page
      .findAll('button')
      .find((button) => button.text() === 'Retry')
      ?.trigger('click')
    await flushPromises()
    expect(page.text()).toContain('This operation is unavailable in this deployment.')
    page.unmount()
  })

  it('exports only reachable External application operations and models with bearer authentication', async () => {
    // The developer download excludes administrative paths, unused models and browser credentials.
    vi.stubGlobal(
      'fetch',
      vi.fn(async () => Response.json(schema)),
    )
    const document = scopedOpenApi(await fetchReferenceContract(new AbortController().signal))
    expect(Object.keys(document.paths)).toEqual(['/application/data-products'])
    expect(Object.keys(document.components.schemas)).toEqual(['ProductPage'])
    expect(document.paths['/application/data-products'].get).toMatchObject({
      security: [{ applicationBearer: [] }],
      parameters: [{ name: 'offset' }],
    })
  })
})
