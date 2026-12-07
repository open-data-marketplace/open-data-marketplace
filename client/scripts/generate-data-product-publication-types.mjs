import { execFileSync } from 'node:child_process'
import { mkdtemp, readFile, writeFile, unlink, rmdir } from 'node:fs/promises'
import { tmpdir } from 'node:os'
import { join } from 'node:path'

const roots = [
  'ProductPublicationDetail',
  'ProductCompatibilityResponse',
  'ReleaseYamlResponse',
  'PublicationReleaseSummaryPage',
  'ProductAssetMemberships',
  'PublicationValidation',
  'UiPublicationRequest',
  'ReleaseResponse',
  'DataProductResponse',
  'DataProductCreate',
  'DataProductPredecessorPage',
  'DataProductDiscoveryItem',
  'UseCaseContractDataProduct',
  'DataProductAssetResponse',
  'AvailableDataProductAssetResponse',
  'AssetDetailRead',
]
const temporary = await mkdtemp(join(tmpdir(), 'marketplace-publication-openapi-'))
const snapshot = join(temporary, 'openapi.json')
try {
  let document
  if (process.env.OPENAPI_SCHEMA_PATH) {
    document = JSON.parse(await readFile(process.env.OPENAPI_SCHEMA_PATH, 'utf8'))
  } else {
    const response = await fetch(
      process.env.OPENAPI_SCHEMA_URL ?? 'http://127.0.0.1:8000/openapi.json',
    )
    if (!response.ok) throw new Error(`OpenAPI request failed: ${response.status}`)
    document = await response.json()
  }
  await writeFile(snapshot, JSON.stringify(document))
  const visited = new Set()
  function generate(name) {
    if (visited.has(name)) return
    visited.add(name)
    // Pydantic emits an unconstrained schema for this existing recursive JSON type.
    if (name === 'JsonValue') return
    const schema = document.components.schemas[name]
    if (!schema) throw new Error(`OpenAPI schema not found: ${name}`)
    function references(value) {
      if (!value || typeof value !== 'object') return
      if (value.$ref) generate(value.$ref.split('/').at(-1))
      for (const child of Object.values(value)) references(child)
    }
    references(schema)
    const filename = name.replace(/([a-z0-9])([A-Z])/g, '$1_$2').toLowerCase()
    execFileSync(process.execPath, ['scripts/generate-domain-type.mjs', name, name, filename], {
      env: { ...process.env, OPENAPI_SCHEMA_PATH: snapshot },
      stdio: 'inherit',
    })
  }
  for (const root of roots) generate(root)
  execFileSync(
    process.execPath,
    ['scripts/generate-domain-type.mjs', 'DataProductResponse', 'DataProduct', 'data_product'],
    {
      env: { ...process.env, OPENAPI_SCHEMA_PATH: snapshot },
      stdio: 'inherit',
    },
  )
} finally {
  await unlink(snapshot).catch((error) => {
    if (error.code !== 'ENOENT') throw error
  })
  await rmdir(temporary)
}
