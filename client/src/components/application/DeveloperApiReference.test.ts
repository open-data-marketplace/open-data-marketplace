import { flushPromises, mount } from '@vue/test-utils'
import { afterEach, describe, expect, it, vi } from 'vitest'
import DeveloperApiReference from './DeveloperApiReference.vue'
import { fetchReferenceContract, scopedOpenApi } from '../../services/developerApiReference'
import { referenceFixture } from './developerApiReference.fixture'

const schema = {
  openapi: '3.1.0',
  info: { version: '1' },
  paths: {
    '/application/data-products': {
      get: {
        'x-access': {
          alternatives: [
            {
              caller: 'external_application' as const,
              permissions: ['data_product_get'],
              domain_scope: 'Exact accountable Data Domain.',
            },
          ],
        },
        'x-application-reference': {
          id: 'list-products',
          group: 'products',
          group_title: 'Data Products',
          title: 'List Data Products',
        },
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
  it('fulfils card navigation focus after asynchronous operation discovery', async () => {
    // Removing the overview card must not lose keyboard focus while the contract is still loading.
    let respond!: (response: Response) => void
    vi.stubGlobal(
      'fetch',
      vi.fn(
        () =>
          new Promise<Response>((resolve) => {
            respond = resolve
          }),
      ),
    )
    const page = mount(DeveloperApiReference, { attachTo: document.body })
    page.vm.focusHeading()
    respond(Response.json(referenceFixture()))
    await flushPromises()
    expect(document.activeElement).toBe(page.get('#developer-reference-operation').element)
    page.unmount()
  })
  it('derives parameters and examples from the contract and searches titles, paths and methods', async () => {
    // The reference presents the integration-facing metadata and ignores browser session parameters.
    const deployed = { ...schema, paths: { ...referenceFixture().paths, ...schema.paths } }
    vi.stubGlobal(
      'fetch',
      vi.fn(async () => Response.json(deployed)),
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

  it('exports server-reviewed operations even without a frontend guide entry', async () => {
    // Permission catalogue coverage must not depend on the hand-authored quickstart list.
    const extended = structuredClone(schema)
    Object.assign(extended.paths, {
      '/data-products/{product_id}/releases': {
        get: {
          operationId: 'list_releases',
          'x-application-permissions': ['data_product_list_releases'],
          'x-access': {
            alternatives: [
              {
                caller: 'external_application',
                permissions: ['data_product_list_releases'],
                domain_scope: 'Exact accountable Data Domain.',
              },
            ],
          },
          responses: { 200: { description: 'Release history' } },
        },
      },
    })
    vi.stubGlobal(
      'fetch',
      vi.fn(async () => Response.json(extended)),
    )
    const document = scopedOpenApi(await fetchReferenceContract(new AbortController().signal))
    expect(document.paths['/data-products/{product_id}/releases']?.get).toMatchObject({
      'x-application-permissions': ['data_product_list_releases'],
    })
    expect(document.paths['/admin/external-applications']).toBeUndefined()
  })

  it('discovers new backend groups and displays actual scope without inventing frontend grants', async () => {
    // Future operations are navigable without adding any client operation entry or sample payload.
    vi.stubGlobal(
      'fetch',
      vi.fn(async () => Response.json(referenceFixture())),
    )
    const page = mount(DeveloperApiReference, { props: { operationId: 'new-server-operation' } })
    await flushPromises()
    expect(page.get('h2').text()).toBe('New supported operation')
    expect(page.text()).toContain('Exact accountable Data Domain.')
    expect(page.text()).toContain('fixture_read')
    expect(page.text()).toContain('Both relationship endpoints must be readable.')
    page.unmount()
  })

  it('excludes familiar application paths when the backend does not admit applications', async () => {
    // A guide URL and even a legacy grant extension cannot manufacture application support.
    const deployed = referenceFixture()
    const entry = deployed.paths['/application/data-products'].get!
    delete entry['x-access']
    entry['x-application-permissions'] = ['data_product_get']
    expect(scopedOpenApi(deployed).paths['/application/data-products']?.get).toBeUndefined()
  })

  it('exports shared operations as application-only authentication without mutating the full contract', () => {
    // Cookie and Agent alternatives stay in full Swagger; the integration document is scoped to applications.
    const deployed = referenceFixture()
    const entry = deployed.paths['/future-report'].get!
    entry.security = [{ browserSession: [] }, { applicationBearer: [] }]
    entry['x-access']!.alternatives.push({
      caller: 'human',
      permissions: ['admin'],
      domain_scope: 'Resource policy.',
    })
    entry['x-human-authorization'] = {
      rule: 'human.fixture',
      actions: [],
      domain_scope: 'Human scope',
      requirements: [],
      human_approval: [],
      enforcement: 'Human service policy',
    }
    entry.description = 'Shared endpoint.\n\n### Access requirements\n\nHuman-only documentation.'
    const output = scopedOpenApi(deployed)
    expect(output.paths['/future-report'].get?.security).toEqual([{ applicationBearer: [] }])
    expect(output.paths['/future-report'].get?.['x-access']?.alternatives).toHaveLength(1)
    expect(entry['x-access']!.alternatives).toHaveLength(2)
    expect(entry.security).toHaveLength(2)
    expect(output.paths['/future-report'].get?.['x-human-authorization']).toBeUndefined()
    expect(output.paths['/future-report'].get?.description).not.toContain(
      'Human-only documentation',
    )
    expect(output.paths['/future-report'].get?.description).toContain(
      'Exact accountable Data Domain.',
    )
    expect(entry['x-human-authorization'].rule).toBe('human.fixture')
  })
})
