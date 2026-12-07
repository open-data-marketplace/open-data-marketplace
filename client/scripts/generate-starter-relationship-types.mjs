import { execFileSync } from 'node:child_process'
import { readFile, writeFile } from 'node:fs/promises'
import { fileURLToPath } from 'node:url'
import { format, resolveConfig } from 'prettier'

// Publish the authoritative starter vocabulary without requiring readers to call an owner-only API.
const definitions = execFileSync(
  'uv',
  [
    'run',
    '--no-sync',
    'python',
    '-c',
    `import json
from app.core.database import model_registry
from app.relationships.type_service import STARTER_TYPES
fields = {"key", "label", "description", "inverse_label"}
print(json.dumps({item.key: item.model_dump(include=fields) for item in sorted(STARTER_TYPES, key=lambda item: item.key)}))
`,
  ],
  { cwd: fileURLToPath(new URL('../../server/', import.meta.url)), encoding: 'utf8' },
)
const target = new URL('../src/services/generated/starter_relationship_types.ts', import.meta.url)
const source = await format(
  `// Generated from server/app/relationships/type_service.py STARTER_TYPES. Do not edit.
import type { RelationshipTypeCreate } from './relationship_type_create'
export const starterRelationshipTypes = ${JSON.stringify(JSON.parse(definitions))} as const satisfies Record<string, Pick<RelationshipTypeCreate, 'key' | 'label' | 'description' | 'inverse_label'>>
`,
  { ...(await resolveConfig(fileURLToPath(target))), filepath: fileURLToPath(target) },
)
if (process.argv.includes('--check')) {
  if ((await readFile(target, 'utf8')) !== source)
    throw new Error('Starter vocabulary is stale. Run npm run generate:relationship-guidance.')
  console.log('Starter relationship guidance matches the authoritative server definitions.')
} else await writeFile(target, source)
