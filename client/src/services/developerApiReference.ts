type Method = 'get' | 'post' | 'put'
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
  parameters?: Parameter[]
  requestBody?: Content
  responses: Record<string, Content & { description: string }>
}

interface OpenApiContract {
  openapi: string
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

// The starter declaration leaves Data Domain, owner and table identity for the integrator to supply.
const declaration = {
  apiVersion: 'v1.1.0',
  kind: 'DataProduct',
  name: 'Account register',
  version: '1.0.0',
  domain: 'REPLACE_WITH_DATA_DOMAIN',
  type: 'subject-oriented',
  status: 'active',
  description: { purpose: 'Make the account register discoverable for governed use.' },
  customProperties: [
    {
      property: 'marketplace',
      vendor: 'marketplace',
      value: {
        profile: 'marketplace-publishing-v1',
        environment: 'catalog',
        owner_reference_kind: 'REPLACE_WITH_OWNER_USERNAME',
        update_frequency: 'daily',
      },
    },
  ],
  outputPorts: [
    {
      name: 'account_register',
      customProperties: [
        {
          property: 'marketplace',
          vendor: 'marketplace',
          value: {
            elements: [
              {
                logical_name: 'account_register',
                kind: 'table',
                qualified_name: 'REPLACE_WITH_TABLE_QUALIFIED_NAME',
              },
            ],
          },
        },
      ],
    },
  ],
}

// Publish only explicitly supported External application operations.
function operation(
  id: string,
  method: Method,
  path: string,
  title: string,
  description: string,
  details: Pick<ReferenceOperation, 'grant' | 'status' | 'body'> = {},
): ReferenceOperation {
  return { id, method, path: '/application' + path, title, description, ...details }
}

export const referenceGroups = [
  {
    id: 'products',
    title: 'Data Products',
    operations: [
      operation(
        'list-products',
        'get',
        '/data-products',
        'List Data Products',
        'List published Data Products in the application’s Data Domain.',
      ),
      operation(
        'get-product',
        'get',
        '/data-products/{product_id}',
        'Get a Data Product',
        'Read a Data Product by its Marketplace ID, including its release and Asset memberships.',
      ),
      operation(
        'stage-product',
        'post',
        '/data-products',
        'Stage a Data Product',
        'Stage a new Data Product. The Data Product Owner must acknowledge ownership in Marketplace before publication. Reuse the same Idempotency-Key when retrying the same declaration.',
        { status: '202', body: { declaration, confirmed: true } },
      ),
      operation(
        'validate-product',
        'post',
        '/data-products/{product_id}/validate',
        'Validate a declaration',
        'Check a release declaration and its compatibility before publishing.',
        {
          body: {
            declaration: { ...declaration, version: '1.0.1' },
            expected_current_version: '1.0.0',
          },
        },
      ),
      operation(
        'publish-product',
        'put',
        '/data-products/{product_id}',
        'Publish a release',
        'Publish a patch or minor release on an acknowledged Data Product, or stage a new major version for ownership acknowledgement.',
        {
          body: {
            declaration: { ...declaration, version: '1.0.1' },
            expected_current_version: '1.0.0',
            confirmed: true,
          },
        },
      ),
    ],
  },
  {
    id: 'quality',
    title: 'Data Quality',
    operations: [
      operation(
        'list-checks',
        'get',
        '/data-quality/checks',
        'List Quality Checks',
        'List Checks in the application’s Data Domain.',
        { grant: 'data_quality_check_read' },
      ),
      operation(
        'get-check',
        'get',
        '/data-quality/checks/{check_id}',
        'Get a Quality Check',
        'Read a Check by its Marketplace ID.',
        { grant: 'data_quality_check_read' },
      ),
      operation(
        'register-check',
        'post',
        '/data-quality/checks',
        'Register a Quality Check',
        'Register a Check on an Asset in the application’s Data Domain.',
        {
          grant: 'data_quality_check_create',
          status: '201',
          body: {
            asset_id: 123,
            external_check_id: 'account-id-required',
            name: 'Account identifier is required',
          },
        },
      ),
      operation(
        'list-results',
        'get',
        '/data-quality/checks/{check_id}/results',
        'List Quality Results',
        'Read the Result history of a Check.',
        { grant: 'data_quality_result_read' },
      ),
      operation(
        'publish-result',
        'post',
        '/data-quality/checks/{check_id}/results',
        'Publish a Quality Result',
        'Publish an immutable Result for a Check owned by the application.',
        {
          grant: 'data_quality_result_publish',
          status: '201',
          body: {
            external_result_id: 'pipeline-run-001',
            outcome: 'pass',
            executed_at: '2026-11-21T14:00:00Z',
          },
        },
      ),
      operation(
        'list-quality-mappings',
        'get',
        '/data-quality/mappings',
        'List Quality mappings',
        'Find catalog mappings available for Soda evidence collection.',
        { grant: 'data_quality_mapping_read' },
      ),
      operation(
        'queue-quality-scan',
        'post',
        '/data-quality/scan-jobs',
        'Queue a Quality scan',
        'Queue Soda evidence collection for one eligible catalog. Poll the job URL returned in the response.',
        {
          grant: 'data_quality_scan_submit',
          status: '202',
          body: { catalog_name: 'example_catalog' },
        },
      ),
      operation(
        'get-quality-scan',
        'get',
        '/data-quality/scan-jobs/{run_id}',
        'Get a Quality scan job',
        'Read the status and metrics of a job submitted by this application.',
        { grant: 'data_quality_scan_job_read' },
      ),
    ],
  },
  {
    id: 'assets',
    title: 'Asset discovery',
    operations: [
      operation(
        'list-assets',
        'get',
        '/assets',
        'List Assets',
        'List discoverable Assets in the application’s Data Domain, with their Data Product usage.',
      ),
      operation(
        'get-asset',
        'get',
        '/assets/{asset_id}',
        'Get an Asset',
        'Read one discoverable Asset and its Data Product usage.',
      ),
    ],
  },
  {
    id: 'scanning',
    title: 'Catalog scanning',
    operations: [
      operation(
        'list-scan-scope',
        'get',
        '/scan-scope',
        'List catalog scan scope',
        'Find catalogs this application can scan and the scope revision to send with a submission.',
        { grant: 'catalog_scan_scope_read' },
      ),
      operation(
        'queue-catalog-scan',
        'post',
        '/catalog-scan-jobs',
        'Queue a catalog scan',
        'Queue a metadata scan for one authorized catalog. Reuse the same Idempotency-Key and body when retrying a submission.',
        {
          grant: 'catalog_scan_submit',
          status: '202',
          body: {
            source_system_id: 7,
            catalog_id: 318,
            expected_scope_revision: 'REPLACE_WITH_SCOPE_REVISION',
          },
        },
      ),
      operation(
        'get-catalog-scan',
        'get',
        '/catalog-scan-jobs/{job_id}',
        'Get a catalog scan job',
        'Poll the job URL to read scan progress and metadata readiness.',
        { grant: 'catalog_scan_job_read' },
      ),
    ],
  },
]

export const defaultReferenceOperation = referenceGroups[0].operations[0].id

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

export function makeRequestExample(entry: ReferenceOperation, parameters: Parameter[]) {
  // Use documented defaults and intentionally fictional path IDs, leaving credentials in shell variables.
  const path = entry.path.replace(/\{([^}]+)\}/g, (_, name: string) =>
    name === 'job_id' ? '00000000-0000-4000-8000-000000000123' : '123',
  )
  const lines = [
    `curl -X ${entry.method.toUpperCase()} "$BASE_URL${path}"`,
    '-H "Authorization: Bearer $APPLICATION_TOKEN"',
    '-H "Accept: application/json"',
  ]
  if (parameters.some(({ name }) => name.toLowerCase() === 'idempotency-key'))
    lines.push('-H "Idempotency-Key: $IDEMPOTENCY_KEY"')
  const paging = parameters.filter(
    ({ name, in: location }) => location === 'query' && ['limit', 'offset'].includes(name),
  )
  if (paging.length) {
    lines.push(
      ...paging.map(
        ({ name, schema }, index) =>
          `${index === 0 ? '-G ' : ''}--data-urlencode "${name}=${String(schema.default)}"`,
      ),
    )
  }
  if (!entry.body) return lines.join(' \\' + '\n  ')
  lines.push('-H "Content-Type: application/json"', "--data-binary @- <<'JSON'")
  return [lines.join(' \\' + '\n  '), JSON.stringify(entry.body, null, 2), 'JSON'].join('\n')
}

export const statusLabels: Record<string, string> = {
  '200': 'OK',
  '201': 'Created',
  '202': 'Accepted',
  '401': 'Unauthorized',
  '403': 'Forbidden',
  '409': 'Conflict',
  '422': 'Unprocessable Content',
}

// Generate schematic examples of required response fields from the deployed response model.
export function responseExample(
  contract: OpenApiContract,
  schema: Schema,
  field = '',
  depth = 0,
): Example {
  if (depth > 12) return null
  if (schema.$ref) {
    const target = contract.components?.schemas?.[schema.$ref.split('/').pop() ?? '']
    return target ? responseExample(contract, target, field, depth + 1) : null
  }
  if (schema.anyOf) {
    const choice = schema.anyOf.find(({ type }) => type === 'null') ?? schema.anyOf[0]
    return responseExample(contract, choice, field, depth + 1)
  }
  if (schema.const !== undefined) return schema.const
  if (schema.default !== undefined) return schema.default
  if (schema.enum?.length) return schema.enum[0]
  if (schema.properties)
    return Object.fromEntries(
      (schema.required ?? []).map((name) => [
        name,
        responseExample(contract, schema.properties?.[name] ?? {}, name, depth + 1),
      ]),
    )
  if (schema.type === 'array') return []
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
  return 'example'
}

export function scopedOpenApi(contract: OpenApiContract) {
  // Export supported operations and their reachable schemas, removing session inputs from the integration document.
  const paths: OpenApiContract['paths'] = {}
  for (const group of referenceGroups) {
    for (const entry of group.operations) {
      const operation = contractOperation(contract, entry)
      if (!operation) continue
      const operations = (paths[entry.path] ??= {})
      operations[entry.method] = {
        ...operation,
        summary: entry.title,
        description: entry.description,
        tags: [group.title],
        security: [{ applicationBearer: [] }],
        parameters: referenceParameters(operation),
      } as ContractOperation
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
    paths,
    components: {
      schemas,
      securitySchemes: { applicationBearer: { type: 'http', scheme: 'bearer' } },
    },
  }
}
