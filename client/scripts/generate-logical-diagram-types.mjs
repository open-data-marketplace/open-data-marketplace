import { spawnSync } from 'node:child_process'

// The diagram adapter consumes the published FastAPI contract, not a parallel schema.
for (const schema of [
  'LogicalDataModelDiagram',
  'LogicalDiagramModel',
  'LogicalDiagramNode',
  'LogicalDiagramAttribute',
  'LogicalDiagramDataType',
  'LogicalDiagramEdge',
  'LogicalDiagramAttributeReference',
  'LogicalDiagramCardinality',
  'LogicalDiagramBoundaryEndpoint',
  'LogicalDiagramBoundaryReference',
  'LogicalDiagramCompleteness',
  'LogicalDiagramCompletenessWarning',
  'LogicalDiagramCapabilities',
  'LogicalDiagramSummary',
]) {
  const filename = schema.replace(/([a-z0-9])([A-Z])/g, '$1_$2').toLowerCase()
  const result = spawnSync(
    process.execPath,
    ['scripts/generate-domain-type.mjs', schema, schema, filename],
    { stdio: 'inherit' },
  )
  if (result.status !== 0) process.exit(result.status ?? 1)
}
