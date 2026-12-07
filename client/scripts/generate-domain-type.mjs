import { mkdir, readFile, writeFile } from 'node:fs/promises'

const schemaUrl = process.env.OPENAPI_SCHEMA_URL ?? 'http://127.0.0.1:8000/openapi.json'
let document
if (process.env.OPENAPI_SCHEMA_PATH) {
  document = JSON.parse(await readFile(process.env.OPENAPI_SCHEMA_PATH, 'utf8'))
} else {
  const response = await fetch(schemaUrl)
  if (!response.ok) throw new Error(`OpenAPI request failed: ${response.status}`)
  document = await response.json()
}
const [schemaName = 'DomainResponse', typeName = 'Domain', fileName = 'domain', queryPath] =
  process.argv.slice(2)
// FastAPI expands query models into parameters rather than component schemas.
const queryParameters = queryPath ? document.paths[queryPath]?.get?.parameters : undefined
const schema = queryPath
  ? queryParameters && {
      properties: Object.fromEntries(
        queryParameters
          .filter((parameter) => parameter.in === 'query')
          .map((parameter) => [parameter.name, parameter.schema]),
      ),
      required: queryParameters
        .filter((parameter) => parameter.in === 'query' && parameter.required)
        .map((parameter) => parameter.name),
    }
  : document.components.schemas[schemaName]
if (!schema) throw new Error(`OpenAPI schema not found: ${schemaName}`)
const types = {
  string: 'string',
  integer: 'number',
  number: 'number',
  boolean: 'boolean',
  null: 'null',
  object: 'Record<string, unknown>',
}
const references = new Set()

function toSnakeCase(value) {
  return value
    .replace(/([a-z0-9])([A-Z])/g, '$1_$2')
    .replaceAll('-', '_')
    .toLocaleLowerCase()
}

function getType(property) {
  // OpenAPI uses an unconstrained schema for audited values whose shape varies by event.
  if (
    Object.keys(property).every((key) =>
      [
        'title',
        'description',
        'examples',
        'default',
        'readOnly',
        'writeOnly',
        'deprecated',
      ].includes(key),
    )
  )
    return 'unknown'
  if ('const' in property) return JSON.stringify(property.const)
  if (property.type === 'array') {
    const item = getType(property.items)
    return /[|]/.test(item) ? `(${item})[]` : `${item}[]`
  }
  if (Array.isArray(property.enum)) {
    return property.enum.map((value) => JSON.stringify(value)).join(' | ')
  }
  if (Array.isArray(property.anyOf)) {
    return [...new Set(property.anyOf.map(getType))].join(' | ')
  }
  if (Array.isArray(property.oneOf)) {
    return [...new Set(property.oneOf.map(getType))].join(' | ')
  }
  if (property.$ref) {
    const reference = property.$ref.split('/').at(-1)
    references.add(reference)
    return reference.replace(/-([A-Za-z])/g, (_, letter) => letter.toUpperCase())
  }

  if (
    property.type === 'object' &&
    property.additionalProperties &&
    typeof property.additionalProperties === 'object'
  ) {
    return `Record<string, ${getType(property.additionalProperties)}>`
  }

  const type = types[property.type]
  if (!type) throw new Error(`Unsupported ${schemaName} field type: ${property.type}`)
  return type
}

const declaration = Array.isArray(schema.enum)
  ? `export type ${typeName} = ${schema.enum.map((value) => JSON.stringify(value)).join(' | ')}\n`
  : !schema.properties
    ? `export type ${typeName} = ${getType(schema)}\n`
    : `export interface ${typeName.replace(/-([A-Za-z])/g, (_, letter) => letter.toUpperCase())} {\n${Object.entries(
        schema.properties,
      )
        .map(([name, property]) => {
          const optional = (schema.required ?? []).includes(name) ? '' : '?'
          return `  ${name}${optional}: ${getType(property)}`
        })
        .join('\n')}\n}\n`
const imports = [...references]
  .filter((reference) => reference !== schemaName)
  .map(
    (reference) =>
      `import type { ${reference.replace(/-([A-Za-z])/g, (_, letter) => letter.toUpperCase())} } from './${toSnakeCase(reference)}'`,
  )
  .join('\n')
const directory = new URL('../src/services/generated/', import.meta.url)
await mkdir(directory, { recursive: true })
await writeFile(
  new URL(`${fileName}.ts`, directory),
  `${queryPath ? `// OpenAPI query: ${queryPath}\n` : ''}${schemaName.includes('-') ? `// OpenAPI schema: ${schemaName}\n` : ''}${imports ? `${imports}\n\n` : ''}${declaration}`,
)
