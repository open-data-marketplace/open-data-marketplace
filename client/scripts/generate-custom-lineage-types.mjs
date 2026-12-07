import { spawnSync } from 'node:child_process'

// Keep browser contracts derived from the FastAPI schema through the existing generator.
for (const schema of [
  'LineageImportRequest',
  'LineageValidation',
  'LineageImportSummary',
  'LineageIssue',
  'LineageResolution',
  'LineageDocument',
  'ImportMetadata',
  'ImportAsset',
  'ImportRelation',
  'ImportTransformation',
  'ImportColumnMapping',
  'LineageLimits',
  'ManualLineageRequest',
  'ManualRelation',
]) {
  const filename = schema.replace(/([a-z0-9])([A-Z])/g, '$1_$2').toLowerCase()
  const result = spawnSync(
    process.execPath,
    ['scripts/generate-domain-type.mjs', schema, schema, filename],
    { stdio: 'inherit', env: process.env },
  )
  if (result.status !== 0) process.exit(result.status ?? 1)
}
