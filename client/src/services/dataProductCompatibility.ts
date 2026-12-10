import { request } from './auth'
import type { JsonValue } from './generated/json_value'
import type { ProductCompatibilityResponse } from './generated/product_compatibility_response'
import type { ReleaseChange } from './generated/release_change'
import type { ReleaseResponse } from './generated/release_response'

export type { ProductCompatibilityResponse }

export interface AssetCompatibilityIssue {
  title: string
  summary: string
  subject: string
  expected: string
  observed: string
  evidenceNote?: string
}

function object(value: JsonValue | undefined): Record<string, JsonValue> | undefined {
  // Release evidence is JSON; only recorded objects can identify a promised Asset.
  return value !== null && typeof value === 'object' && !Array.isArray(value) ? value : undefined
}

function text(value: JsonValue | undefined): string {
  // Keep explicit absence distinct from missing evidence when explaining a scan finding.
  return value === undefined
    ? 'Not recorded'
    : value === null
      ? 'None'
      : typeof value === 'object'
        ? JSON.stringify(value)
        : String(value)
}

function columnSchema(element: Record<string, JsonValue>): string {
  // Describe the published column contract rather than its current, possibly changed metadata.
  const facts = { ...object(element.metadata), ...object(element.attributes) }
  return [
    text(facts.native_type ?? facts.data_type),
    typeof facts.nullable === 'boolean' ? (facts.nullable ? 'nullable' : 'required') : null,
  ]
    .filter(Boolean)
    .join(', ')
}

function explain(
  change: ReleaseChange,
  element: Record<string, JsonValue>,
  parent?: Record<string, JsonValue>,
): AssetCompatibilityIssue {
  // Use business-readable reasons while retaining exact expected and observed schema values.
  const name = text(element.catalog_name)
  const subject = parent ? `${text(parent.catalog_name)}.${name}` : name
  if (change.code === 'COLUMN_REMOVED')
    return {
      title: 'Column removed',
      summary: `Missing column: ${name}`,
      subject,
      expected: columnSchema(element),
      observed: 'Column not found',
    }
  if (change.code === 'OKF_BUNDLE_UNAVAILABLE' || change.code === 'OKF_BUNDLE_MARKERS_MISSING') {
    const missingMarkers = change.code === 'OKF_BUNDLE_MARKERS_MISSING'
    const title = missingMarkers ? 'OKF bundle markers missing' : 'OKF bundle unavailable'
    return {
      title,
      summary: missingMarkers
        ? `${name} is missing one or more required marker files`
        : `${name} is unavailable at its published location`,
      subject,
      expected: missingMarkers
        ? 'Both index.md and okf-validation.json at the bundle root'
        : text(element.qualified_name),
      observed: missingMarkers ? 'One or both required markers are absent' : 'Bundle not found',
    }
  }
  if (change.code === 'COLUMN_ADDED')
    return {
      title: 'Required column added',
      summary: `Required column added: ${name}`,
      subject,
      expected: 'No required column in the published schema',
      observed: columnSchema(element),
    }
  if (
    change.code === 'TABLE_REMOVED' ||
    change.code === 'DATABASE_REMOVED' ||
    change.code === 'SCHEMA_REMOVED'
  )
    return {
      title: 'Asset removed',
      summary: `${name} is no longer found`,
      subject,
      expected: 'Present in the published schema',
      observed: 'Asset not found',
    }
  if (change.code === 'CONSUMER_NAME_CHANGED') {
    const kind = element.kind === 'column' ? 'Column' : 'Table'
    return {
      title: `${kind} renamed`,
      summary: `${kind} renamed: ${text(change.before)} → ${text(change.after)}`,
      subject,
      expected: text(change.before),
      observed: text(change.after),
    }
  }
  if (change.code === 'TYPE_CHANGED')
    return {
      title: 'Column type changed',
      summary: `Type changed: ${text(change.before)} → ${text(change.after)}`,
      subject,
      expected: text(change.before),
      observed: text(change.after),
    }
  if (change.code === 'NULLABILITY_CHANGED') {
    const expected = change.before === true ? 'Nullable' : 'Required'
    const observed = change.after === true ? 'Nullable' : 'Required'
    return {
      title: 'Nullability changed',
      summary: `Nullability changed: ${expected.toLowerCase()} → ${observed.toLowerCase()}`,
      subject,
      expected,
      observed,
    }
  }
  const title =
    (
      {
        PHYSICAL_MAPPING_CHANGED: 'Asset mapping changed',
        PRECISION_CHANGED: 'Precision changed',
        SCALE_CHANGED: 'Scale changed',
        CONSTRAINT_CHANGED: 'Constraint changed',
        STRUCTURE_CHANGED: 'Structure changed',
        RELATIONSHIP_REMOVED: 'Relationship removed',
        RELATIONSHIP_ADDED: 'Relationship changed',
      } as Record<string, string>
    )[change.code] ?? 'Published schema changed'
  const path = change.path.split('/')
  const fact = path[path.length - 1]?.split('_').join(' ')
  return {
    title,
    summary: fact && change.code.endsWith('_CHANGED') ? `${title}: ${fact}` : title,
    subject,
    expected: text(change.before),
    observed: text(change.after),
  }
}

export function assetCompatibilityIssues(
  assessment: ProductCompatibilityResponse,
  snapshot: ReleaseResponse['schema_snapshot'],
): Map<number, AssetCompatibilityIssue[]> {
  // Attribute inferred column changes to their explicitly published table, without inventing memberships.
  const elements = object(snapshot.elements) ?? {}
  const identities = object(snapshot.asset_identities) ?? {}
  const inferred = new Set(
    Array.isArray(snapshot.inferred_elements) ? snapshot.inferred_elements : [],
  )
  const explicit = new Set(
    Object.entries(elements)
      .filter(([name]) => !inferred.has(name))
      .map(([, value]) => object(value)?.asset_id)
      .filter((id): id is number => typeof id === 'number'),
  )
  const owners = new Map<number, number[]>()
  const subjects = new Map<number, string>()
  for (const [name, value] of Object.entries(elements)) {
    // Relationship endpoints may be inferred columns; their explicit table promises are affected too.
    const element = object(value)
    if (!element || typeof element.asset_id !== 'number') continue
    const parent = object(elements[`${name.split('/')[0]}/${text(element.parent)}`])
    const parentId = object(identities[name])?.parent_asset_id ?? parent?.asset_id
    owners.set(
      element.asset_id,
      [element.asset_id, parentId].filter(
        (id): id is number => typeof id === 'number' && explicit.has(id),
      ),
    )
    subjects.set(
      element.asset_id,
      parent
        ? `${text(parent.catalog_name)}.${text(element.catalog_name)}`
        : text(element.catalog_name),
    )
  }
  const changes = assessment.sources
    .flatMap((source) => source.findings)
    .filter((change) => change.category === 'breaking')
  // An incomplete scan may retain earlier breaking evidence until a repair can be fully verified.
  const incomplete = new Set(
    assessment.sources
      .filter((source) =>
        source.warnings.some((warning) => warning.code === 'SCAN_COMPATIBILITY_UNKNOWN'),
      )
      .flatMap((source) => source.findings),
  )
  const removed = new Set(
    changes
      .filter((change) => ['COLUMN_REMOVED', 'TABLE_REMOVED'].includes(change.code))
      .map((change) => object(change.before)?.asset_id),
  )
  const renamed = new Set(
    changes
      .filter((change) => change.code === 'CONSUMER_NAME_CHANGED')
      .map((change) => change.path.split('/')[2]),
  )
  const issues = new Map<number, AssetCompatibilityIssue[]>()
  for (const change of changes) {
    // Membership and containment removals repeat the more useful missing-Asset finding.
    if (change.code === 'EXPOSED_MEMBERSHIP_CHANGED') continue
    const parts = change.path
      .split('/')
      .slice(1)
      .map((part) => part.split('~1').join('/').split('~0').join('~'))
    if (
      change.code === 'PHYSICAL_MAPPING_CHANGED' &&
      parts[2] === 'qualified_name' &&
      renamed.has(change.path.split('/')[2]) &&
      typeof change.before === 'string' &&
      typeof change.after === 'string' &&
      change.before.slice(0, change.before.lastIndexOf('/')) ===
        change.after.slice(0, change.after.lastIndexOf('/'))
    )
      continue
    const name = parts[0] === 'elements' ? parts[1] : undefined
    const element =
      (name ? object(elements[name]) : undefined) ?? object(change.before) ?? object(change.after)
    if (!element) continue
    const parentKey = name ? `${name.split('/')[0]}/${text(element.parent)}` : ''
    const parent = object(elements[parentKey])
    const parentId =
      (name ? object(identities[name])?.parent_asset_id : undefined) ?? parent?.asset_id
    let affected: JsonValue[] = [element.asset_id ?? null, parentId ?? null]
    if (parts[0] === 'relationships') {
      if (
        element.type === 'contains' &&
        (removed.has(element.source_asset_id) || removed.has(element.target_asset_id))
      )
        continue
      affected = [element.source_asset_id ?? null, element.target_asset_id ?? null]
    }
    let explanation = explain(change, element, parent)
    if (parts[0] === 'relationships') {
      const source =
        typeof element.source_asset_id === 'number'
          ? subjects.get(element.source_asset_id)
          : undefined
      const target =
        typeof element.target_asset_id === 'number'
          ? subjects.get(element.target_asset_id)
          : undefined
      explanation = {
        title:
          change.code === 'RELATIONSHIP_REMOVED' ? 'Relationship removed' : 'Relationship changed',
        summary:
          change.code === 'RELATIONSHIP_REMOVED'
            ? 'Published relationship removed'
            : 'Published relationship changed',
        subject: [source, target].filter(Boolean).join(' → '),
        expected: `Published ${text(element.type)} relationship`,
        observed:
          change.code === 'RELATIONSHIP_REMOVED'
            ? 'Relationship not found'
            : 'Relationship differs from the baseline',
      }
    }
    const affectedOwners = new Set(
      affected.flatMap((id) => (typeof id === 'number' ? (owners.get(id) ?? [id]) : [])),
    )
    if (incomplete.has(change))
      explanation.evidenceNote =
        'Some scan evidence is incomplete; this finding remains unresolved.'
    for (const id of affectedOwners) {
      if (!explicit.has(id)) continue
      const existing = issues.get(id) ?? []
      if (!existing.some((issue) => JSON.stringify(issue) === JSON.stringify(explanation)))
        existing.push(explanation)
      issues.set(id, existing)
    }
  }
  return issues
}

export async function getProductCompatibility(id: number, version: string) {
  // Bind row explanations to the current immutable baseline, not a later version or live descriptions.
  const assessment = await request<ProductCompatibilityResponse>(
    `/data-products/${id}/compatibility`,
    'GET',
  )
  if (assessment.version !== version)
    throw new Error(
      'The published version changed. Reload the product to view its current compatibility.',
    )
  if (assessment.status !== 'broken')
    return { assessment, issues: new Map<number, AssetCompatibilityIssue[]>() }
  const release = await request<ReleaseResponse>(
    `/data-products/${id}/releases/${encodeURIComponent(version)}`,
    'GET',
  )
  return { assessment, issues: assetCompatibilityIssues(assessment, release.schema_snapshot) }
}
