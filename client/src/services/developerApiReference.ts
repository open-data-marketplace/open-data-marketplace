import type { OperationAccess } from './generated/operation_access'
import type { ApplicationApiPermissionGroup } from './generated/application_api_permission_group'
import type { HumanOperationAccess } from './generated/human_operation_access'

type Method = 'get' | 'post' | 'put' | 'patch' | 'delete' | 'head' | 'options' | 'trace'
type Example = string | number | boolean | null | Example[] | { [key: string]: Example }

interface Schema {
  $ref?: string
  type?: string
  format?: string
  description?: string
  default?: Example
  const?: Example
  enum?: Example[]
  anyOf?: Schema[]
  properties?: Record<string, Schema>
  required?: string[]
  minimum?: number
  maximum?: number
  exclusiveMinimum?: number
  minLength?: number
  minItems?: number
  items?: Schema
}

interface Content {
  content?: { 'application/json'?: { schema: Schema } }
}

export interface Parameter {
  name: string
  in: string
  required?: boolean
  description?: string
  schema: Schema
}

interface ContractOperation {
  operationId: string
  summary?: string
  description?: string
  security?: Record<string, string[]>[]
  'x-access'?: OperationAccess
  'x-application-reference'?: {
    id: string
    group: string
    group_title: string
    title?: string
    description?: string
    body?: Example
    status?: string
  }
  'x-application-permissions'?: string[]
  'x-human-authorization'?: HumanOperationAccess
  parameters?: Parameter[]
  requestBody?: Content
  responses: Record<string, Content & { description: string }>
}

interface OpenApiContract {
  openapi: string
  'x-application-permission-groups'?: ApplicationApiPermissionGroup[]
  info: { version: string }
  paths: Record<string, Partial<Record<Method, ContractOperation>>>
  components?: { schemas?: Record<string, Schema> }
}

export interface ReferenceOperation {
  id: string
  method: Method
  path: string
  title: string
  description: string
  grant?: string
  status?: string
  body?: Example
}

// Existing guide URLs remain stable; operation eligibility is defined exclusively by backend access metadata.
export const defaultReferenceOperation = 'list-products'

export function applicationReferenceGroups(contract: OpenApiContract | null) {
  // Discover every admitted operation, including future groups and per-source application workflows.
  const groups = new Map<string, { id: string; title: string; operations: ReferenceOperation[] }>()
  for (const [path, methods] of Object.entries(contract?.paths ?? {})) {
    for (const method of [
      'get',
      'post',
      'put',
      'patch',
      'delete',
      'head',
      'options',
      'trace',
    ] as const) {
      const operation = methods[method]
      if (
        !operation?.['x-access']?.alternatives.some(
          (access) => access.caller === 'external_application',
        )
      )
        continue
      const metadata = operation['x-application-reference']
      const id = metadata?.group ?? 'application'
      const group = groups.get(id) ?? {
        id,
        title: metadata?.group_title ?? 'Application API',
        operations: [],
      }
      group.operations.push({
        id: metadata?.id ?? operation.operationId,
        method,
        path,
        title: metadata?.title ?? operation.summary ?? operation.operationId,
        description:
          metadata?.description ??
          operation.description?.split('### Access requirements')[0]?.trim() ??
          '',
        body: metadata?.body,
        status: metadata?.status,
      })
      groups.set(id, group)
    }
  }
  return [...groups.values()]
}

// Fetch schema metadata only when an integrator opens the reference. Example requests never run here.
export async function fetchReferenceContract(signal: AbortSignal): Promise<OpenApiContract> {
  const response = await fetch('/api/openapi.json', { signal, credentials: 'same-origin' })
  if (!response.ok) throw new Error('OpenAPI is unavailable.')
  const contract = (await response.json()) as OpenApiContract
  if (!contract?.openapi || !contract.info || !contract.paths)
    throw new Error('Invalid OpenAPI document.')
  return contract
}

export function contractOperation(contract: OpenApiContract | null, entry: ReferenceOperation) {
  // Older deployments may omit an operation that the portal knows about.
  return contract?.paths[entry.path]?.[entry.method]
}

export function referenceParameters(operation?: ContractOperation) {
  // Authorization is documented as bearer authentication, independently of FastAPI's header inputs.
  return (operation?.parameters ?? []).filter(
    (parameter) => parameter.in !== 'cookie' && parameter.name.toLowerCase() !== 'authorization',
  )
}

export function parameterType(schema: Schema): string {
  // Nullable parameters typically use anyOf in FastAPI's OpenAPI 3.1 schema.
  const value = schema.anyOf?.find((variant) => variant.type !== 'null') ?? schema
  return value.format ?? value.type ?? 'value'
}

export function parameterDescription(parameter: Parameter): string {
  // Translate list paging bounds into the language used in Marketplace's integration docs.
  if (parameter.description || parameter.schema.description)
    return parameter.description ?? parameter.schema.description ?? ''
  if (parameter.name === 'offset') return 'Number of items to skip.'
  if (parameter.name === 'limit')
    return `Maximum items to return (${parameter.schema.minimum}–${parameter.schema.maximum}).`
  return '—'
}

export function jsonSchema(contract: OpenApiContract | null, source?: Content) {
  // Expand the root model so the field definitions are visible in the reference panel.
  const schema = source?.content?.['application/json']?.schema
  return schema?.$ref ? contract?.components?.schemas?.[schema.$ref.split('/').pop() ?? ''] : schema
}

export function makeContractRequestExample(
  contract: OpenApiContract | null,
  entry: ReferenceOperation,
  path = entry.path,
  query: Record<string, string | number> = {},
) {
  // Guides and reference panels use one deployed request model, with curated payloads taking precedence.
  const definition = contractOperation(contract, entry)
  const schema = jsonSchema(contract, definition?.requestBody)
  const body =
    entry.body !== undefined
      ? entry.body
      : contract && schema
        ? requestBodyExample(contract, schema)
        : undefined
  // Walkthroughs can demonstrate filters only when the deployed operation actually supports them.
  const parameters = referenceParameters(definition).map((parameter) =>
    parameter.in === 'query' && Object.prototype.hasOwnProperty.call(query, parameter.name)
      ? { ...parameter, schema: { ...parameter.schema, default: query[parameter.name] } }
      : parameter,
  )
  return makeRequestExample({ ...entry, path, body }, parameters)
}

export function makeRequestExample(entry: ReferenceOperation, parameters: Parameter[]) {
  // Use documented defaults and intentionally fictional path IDs, leaving credentials in shell variables.
  const path = entry.path.replace(/\{([^}]+)\}/g, (_, name: string) => {
    // Semantic versions and source codes are not numeric catalogue identities.
    const schema = parameters.find(
      (parameter) => parameter.in === 'path' && parameter.name === name,
    )?.schema
    if (schema?.format === 'uuid' || name === 'job_id')
      return '00000000-0000-4000-8000-000000000123'
    if (name === 'version') return '1.0.0'
    if (name === 'source_code') return 'REPLACE_WITH_SOURCE_CODE'
    return '123'
  })
  const query = parameters.filter(
    ({ in: location, required, schema }) =>
      location === 'query' &&
      (required ||
        (schema.default !== undefined &&
          schema.default !== null &&
          !Array.isArray(schema.default))),
  )
  const queryValues = query.flatMap(({ name, schema }) => {
    // Repeat array selectors and omit absent defaults instead of emitting the literal word undefined.
    const value = schema.default ?? 'REPLACE_WITH_' + name.toUpperCase()
    return (Array.isArray(value) ? value : [value]).map((item) => [name, String(item)] as const)
  })
  const useQueryFlags = entry.method === 'get' || entry.method === 'head'
  const suffix =
    !useQueryFlags && queryValues.length
      ? '?' + new URLSearchParams(queryValues.map(([name, value]) => [name, value])).toString()
      : ''
  const lines = [
    `curl -X ${entry.method.toUpperCase()} "$BASE_URL${path}${suffix}"`,
    '-H "Authorization: Bearer $APPLICATION_TOKEN"',
    '-H "Accept: application/json"',
  ]
  if (parameters.some(({ name }) => name.toLowerCase() === 'idempotency-key'))
    lines.push('-H "Idempotency-Key: $IDEMPOTENCY_KEY"')
  // Authoring writes target the ETag returned by the draft workspace read.
  if (parameters.some(({ name }) => name.toLowerCase() === 'if-match'))
    lines.push('-H "If-Match: $ETAG"')
  if (useQueryFlags && queryValues.length) {
    lines.push(
      ...queryValues.map(
        ([name, value], index) =>
          `${index === 0 ? '-G ' : ''}--data-urlencode "${`${name}=${value}`.replace(/[\\"$`]/g, '\\$&')}"`,
      ),
    )
  }
  if (entry.body === undefined) return lines.join(' \\' + '\n  ')
  lines.push('-H "Content-Type: application/json"', "--data-binary @- <<'JSON'")
  return [lines.join(' \\' + '\n  '), JSON.stringify(entry.body, null, 2), 'JSON'].join('\n')
}

export const statusLabels: Record<string, string> = {
  '200': 'OK',
  '201': 'Created',
  '202': 'Accepted',
  '401': 'Unauthorized',
  '403': 'Forbidden',
  '404': 'Not Found',
  '409': 'Conflict',
  '412': 'Precondition Failed',
  '422': 'Unprocessable Content',
  '428': 'Precondition Required',
  '503': 'Service Unavailable',
}

// Generate schematic examples of required response fields from the deployed response model.
export function responseExample(
  contract: OpenApiContract,
  schema: Schema,
  field = '',
  depth = 0,
  request = false,
): Example {
  if (depth > 12) return null
  if (schema.$ref) {
    const target = contract.components?.schemas?.[schema.$ref.split('/').pop() ?? '']
    return target ? responseExample(contract, target, field, depth + 1, request) : null
  }
  if (schema.anyOf) {
    const choice =
      schema.anyOf.find(({ type }) => (request ? type !== 'null' : type === 'null')) ??
      schema.anyOf[0]
    return responseExample(contract, choice, field, depth + 1, request)
  }
  if (schema.const !== undefined) return schema.const
  if (schema.default !== undefined) return schema.default
  if (schema.enum?.length) return schema.enum[0]
  if (schema.properties)
    return Object.fromEntries(
      (schema.required ?? []).map((name) => [
        name,
        responseExample(contract, schema.properties?.[name] ?? {}, name, depth + 1, request),
      ]),
    )
  if (schema.type === 'array')
    return request
      ? Array.from({ length: Math.min(schema.minItems ?? 0, 10) }, () =>
          responseExample(contract, schema.items ?? {}, field, depth + 1, true),
        )
      : []
  if (schema.type === 'object') return {}
  if (schema.type === 'boolean') return false
  if (schema.type === 'integer' || schema.type === 'number')
    return (
      { limit: 50, offset: 0, total: 0, domain_id: 12 }[field] ??
      schema.minimum ??
      (schema.exclusiveMinimum ?? 0) + 1
    )
  if (schema.type === 'null') return null
  if (schema.format === 'uuid') return '00000000-0000-4000-8000-000000000123'
  if (schema.format === 'date-time') return '2026-11-21T14:00:00Z'
  return request && (schema.minLength ?? 0) > 7 ? 'REPLACE_WITH_' + field.toUpperCase() : 'example'
}

export function requestBodyExample(contract: OpenApiContract, schema: Schema): Example {
  // Required write fields remain visible even when an operation has no curated guide payload.
  return responseExample(contract, schema, '', 0, true)
}

export function scopedOpenApi(contract: OpenApiContract) {
  // Project only backend-admitted application callers; frontend examples cannot add operations.
  const paths: OpenApiContract['paths'] = {}
  for (const group of applicationReferenceGroups(contract)) {
    for (const entry of group.operations) {
      const operation = contractOperation(contract, entry)
      if (!operation) continue
      const operations = (paths[entry.path] ??= {})
      // Human policy stays in the full reference; application exports describe only their admitted caller.
      const alternatives = operation['x-access']!.alternatives.filter(
        (access) => access.caller === 'external_application',
      )
      const projection: ContractOperation = {
        ...operation,
        description: [
          operation.description?.split('\n\n### Access requirements')[0] ?? '',
          '### Access requirements',
          ...alternatives.map((access) =>
            [
              '**External application**',
              `Required permissions: ${(access.permissions ?? []).join(', ') || 'See conditions.'}`,
              `Data Domain: ${access.domain_scope}`,
              `Conditions: ${(access.conditions ?? []).join(' ')}`,
              `Human approval: ${(access.human_approval ?? []).join(' ') || 'No separate approval step documented.'}`,
            ].join('\n\n'),
          ),
        ].join('\n\n'),
        security: [{ applicationBearer: [] }],
        'x-access': {
          alternatives,
        },
        parameters: referenceParameters(operation),
      }
      delete projection['x-human-authorization']
      operations[entry.method] = projection
    }
  }
  const schemas: Record<string, Schema> = {}
  function collectSchemas(value: unknown) {
    // Visit each component once, even if a model recursively refers to itself.
    if (!value || typeof value !== 'object') return
    if (
      '$ref' in value &&
      typeof value.$ref === 'string' &&
      value.$ref.startsWith('#/components/schemas/')
    ) {
      const name = value.$ref.split('/').pop() ?? ''
      const schema = contract.components?.schemas?.[name]
      if (schema && !Object.prototype.hasOwnProperty.call(schemas, name)) {
        schemas[name] = schema
        collectSchemas(schema)
      }
    }
    Object.values(value).forEach(collectSchemas)
  }
  collectSchemas(paths)
  return {
    openapi: contract.openapi,
    info: { title: 'Marketplace External application API', version: contract.info.version },
    'x-application-permission-groups': contract['x-application-permission-groups'],
    paths,
    components: {
      schemas,
      securitySchemes: { applicationBearer: { type: 'http', scheme: 'bearer' } },
    },
  }
}
