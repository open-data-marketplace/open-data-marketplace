import { describe, expect, it } from 'vitest'
import {
  makeRequestExample,
  makeContractRequestExample,
  requestBodyExample,
  type ReferenceOperation,
} from './developerApiReference'

const operation: ReferenceOperation = {
  id: 'example',
  method: 'get',
  path: '/data-products/{product_id}/releases/{version}',
  title: 'Release',
  description: 'Read an immutable release.',
}

describe('integration request examples', () => {
  it('uses walkthrough filters only for supported deployed query parameters', () => {
    // Filters replace defaults once; an unsupported guide option cannot invent an API parameter.
    const contract = {
      openapi: '3.1.0',
      info: { version: '1' },
      paths: {
        '/example': {
          get: {
            operationId: 'example',
            responses: {},
            parameters: [{ name: 'search', in: 'query', schema: { type: 'string', default: '' } }],
          },
        },
      },
    }
    const request = makeContractRequestExample(
      contract,
      { ...operation, path: '/example' },
      '/example',
      { search: 'accounts', unsupported: 'hidden' },
    )
    expect(request).toContain('--data-urlencode "search=accounts"')
    expect(request.match(/--data-urlencode "search=/g)).toHaveLength(1)
    expect(request).not.toContain('unsupported')
    expect(contract.paths['/example'].get.parameters[0]?.schema.default).toBe('')
  })
  it('includes the current Term ETag for concurrency-protected authoring', () => {
    // Copyable writes must retain the exact state the integration previously read.
    expect(
      makeRequestExample({ ...operation, method: 'put' }, [
        { name: 'if-match', in: 'header', schema: { type: 'string' } },
      ]),
    ).toContain('-H "If-Match: $ETAG"')
  })
  it('uses a semantic version rather than an invalid numeric version in release URLs', () => {
    // A copyable release request must satisfy the endpoint version syntax before selecting a real record.
    expect(makeRequestExample(operation, [])).toContain('/data-products/123/releases/1.0.0')
  })

  it('omits missing query defaults and includes real false/zero defaults', () => {
    // Optional filters cannot become the literal string undefined in an integration request.
    const value = makeRequestExample(operation, [
      { name: 'limit', in: 'query', schema: { type: 'integer' } },
      { name: 'offset', in: 'query', schema: { type: 'integer', default: 0 } },
      { name: 'include_retired', in: 'query', schema: { type: 'boolean', default: false } },
    ])
    expect(value).not.toContain('undefined')
    expect(value).not.toContain('limit=')
    expect(value).toContain('offset=0')
    expect(value).toContain('include_retired=false')
  })

  it('keeps POST JSON in the request body when query filters are present', () => {
    // curl -G would also move --data-binary into the URL, leaving the server without its required body.
    const value = makeRequestExample({ ...operation, method: 'post', body: { name: 'Glossary' } }, [
      {
        name: 'scope',
        in: 'query',
        required: true,
        schema: { type: 'string', default: 'Finance & risk' },
      },
    ])
    expect(value).toContain('?scope=Finance+%26+risk')
    expect(value).not.toContain('-G')
    expect(value).toContain('--data-binary')
  })

  it.each([null, false, 0])('retains explicit JSON body %s', (body) => {
    // False and null bodies are deliberate JSON values, not missing examples.
    expect(makeRequestExample({ ...operation, method: 'post', body }, [])).toContain(
      `\n${JSON.stringify(body)}\nJSON`,
    )
  })

  it('generates required write fields and a non-clearing nullable value without a curated payload', () => {
    // New authoring endpoints still provide a request body, while optional destructive clearing is not the default.
    const contract = { openapi: '3.1.0', info: { version: '1' }, paths: {} }
    const body = requestBodyExample(contract, {
      type: 'object',
      required: ['description', 'owners'],
      properties: {
        description: { anyOf: [{ type: 'string' }, { type: 'null' }] },
        owners: { type: 'array', minItems: 1, items: { type: 'integer', minimum: 1 } },
        unused: { type: 'string' },
      },
    })
    expect(body).toEqual({ description: 'example', owners: [1] })
  })
})
