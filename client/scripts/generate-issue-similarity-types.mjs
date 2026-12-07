import { execFileSync } from 'node:child_process'
import { mkdtemp, readFile, rm } from 'node:fs/promises'
import { tmpdir } from 'node:os'
import { join } from 'node:path'
import { fileURLToPath } from 'node:url'

// MCP-only models are not in FastAPI OpenAPI; export their authoritative Pydantic schemas.
const server = fileURLToPath(new URL('../../server/', import.meta.url))
const directory = await mkdtemp(join(tmpdir(), 'issue-similarity-'))
const path = join(directory, 'openapi.json')
try {
  execFileSync(
    'uv',
    [
      'run',
      'python',
      '-c',
      `import json, sys
from app.core.database import model_registry
from app.data_issues.similarity import SimilarIssueInput, SimilarIssuePage
schemas = {}
for model in (SimilarIssueInput, SimilarIssuePage):
    schema = model.model_json_schema(ref_template='#/components/schemas/{model}')
    schemas.update(schema.pop('$defs', {}))
    schemas[model.__name__] = schema
with open(sys.argv[1], 'w') as target:
    json.dump({'components': {'schemas': schemas}}, target)
`,
      path,
    ],
    { cwd: server, stdio: 'inherit' },
  )
  const document = JSON.parse(await readFile(path, 'utf8'))
  // Reuse the existing generator so HTTP and MCP contracts follow the same conventions.
  for (const name of Object.keys(document.components.schemas)) {
    const file = name.replace(/([a-z0-9])([A-Z])/g, '$1_$2').toLowerCase()
    execFileSync(process.execPath, ['scripts/generate-domain-type.mjs', name, name, file], {
      env: { ...process.env, OPENAPI_SCHEMA_PATH: path },
      stdio: 'inherit',
    })
  }
} finally {
  await rm(directory, { recursive: true, force: true })
}
