import type { JsonValue } from './generated/json_value'
import type { RevisionResponse } from './generated/revision_response'
import type { TableBinding } from './generated/table_binding'

export function record(value: JsonValue | undefined): Record<string, JsonValue> {
  // Standard schema objects are read from the selected persisted snapshot, never today's Asset metadata.
  return value && typeof value === 'object' && !Array.isArray(value) ? value : {}
}
export function schemaObject(
  revision: Pick<RevisionResponse, 'odcs_document'>,
  binding: TableBinding,
) {
  // Stable object IDs distinguish identically named tables in different catalogs and Products.
  const schema = revision.odcs_document?.schema
  return record(
    Array.isArray(schema)
      ? schema.find((item) => record(item).id === binding.odcs_object_id)
      : undefined,
  )
}
export function schemaColumns(
  revision: Pick<RevisionResponse, 'odcs_document'>,
  binding: TableBinding,
) {
  // Bindings preserve each column's parent table, classification and original physical identity.
  const properties = schemaObject(revision, binding).properties
  // Match properties once per table, retaining the first occurrence in older snapshots.
  const byId = new Map<string, Record<string, JsonValue>>()
  if (Array.isArray(properties)) {
    for (const property of properties) {
      const metadata = record(property)
      if (typeof metadata.id === 'string' && !byId.has(metadata.id)) byId.set(metadata.id, metadata)
    }
  }
  return (binding.columns ?? []).map((column) => {
    const metadata = byId.get(column.odcs_property_id) ?? {}
    return {
      id: column.column_asset_id,
      name: String(metadata.name ?? column.column_asset_id),
      type: String(metadata.logicalType ?? 'unknown'),
      physicalType: String(metadata.physicalType ?? ''),
      description: String(metadata.description ?? ''),
      classification: column.classification_code,
    }
  })
}
export function odcsYaml(document: Record<string, JsonValue>): string {
  // JSON-valued ODCS is serialized as a lossless YAML 1.2 subset: quote strings to preserve dates, booleans and SQL-looking text.
  const scalar = (value: JsonValue) => {
    // Escape Unicode line separators and spell scientific numbers so common YAML readers preserve their values too.
    const encoded = JSON.stringify(value).replace(
      /[\u0085\u2028\u2029]/g,
      (character) => `\\u${character.charCodeAt(0).toString(16).padStart(4, '0')}`,
    )
    return typeof value === 'number' ? encoded.replace(/^(-?\d+)(e[+-]\d+)$/i, '$1.0$2') : encoded
  }
  const key = (value: string) =>
    /^[A-Za-z_][A-Za-z0-9_.-]*$/.test(value) &&
    !/^(null|true|false|yes|no|on|off|y|n)$/i.test(value)
      ? value
      : scalar(value)
  const lines = (value: JsonValue, depth: number): string[] => {
    const indent = '  '.repeat(depth)
    if (Array.isArray(value) && value.length)
      return value.flatMap((item) => {
        if (item !== null && typeof item === 'object' && Object.keys(item).length)
          return [`${indent}-`, ...lines(item, depth + 1)]
        return [`${indent}- ${scalar(item)}`]
      })
    if (
      value !== null &&
      !Array.isArray(value) &&
      typeof value === 'object' &&
      Object.keys(value).length
    )
      return Object.entries(value).flatMap(([name, item]) => {
        if (item !== null && typeof item === 'object' && Object.keys(item).length)
          return [`${indent}${key(name)}:`, ...lines(item, depth + 1)]
        return [`${indent}${key(name)}: ${scalar(item)}`]
      })
    return [`${indent}${scalar(value)}`]
  }
  return `${lines(document, 0).join('\n')}\n`
}

export function odcsComparison(base: RevisionResponse, target: RevisionResponse) {
  // Legacy revisions gain a comparison-only allowlist; immutable exports always retain the original YAML.
  const exact = {
    baseText: base.odcs_yaml ?? '',
    targetText: target.odcs_yaml ?? '',
    derived: false,
    unavailable: false,
  }
  const scopeEntry = (revision: RevisionResponse) => {
    const entries = revision.odcs_document?.customProperties
    const matches = Array.isArray(entries)
      ? entries.filter(
          (entry) =>
            record(entry).vendor === 'marketplace' && record(entry).property === 'contractScope',
        )
      : []
    return matches.length === 1 ? record(matches[0]) : null
  }
  const entries = [scopeEntry(base), scopeEntry(target)]
  if (entries.some((entry) => entry === null)) return exact
  const scopes = entries.map((entry) => record(entry?.value))
  const missing = scopes.map((scope) => scope.effective_access === undefined)
  if (missing[0] === missing[1]) return exact
  if ([base, target].some((revision, index) => missing[index] && !revision.policies?.columns))
    return { ...exact, unavailable: true }
  const documents = [base, target].map((revision, index) => {
    if (!missing[index]) return revision.odcs_document!
    const excluded = new Set(
      revision.policies?.tables
        ?.filter((table) => table.action === 'exclude')
        .map((table) => `${table.data_product_id}:${table.table_asset_id}`),
    )
    const tables = new Map<string, { product: number; table: number; columns: number[] }>()
    for (const column of revision.policies?.columns ?? []) {
      const key = `${column.data_product_id}:${column.table_asset_id}`
      if (column.action === 'exclude' || excluded.has(key)) continue
      const table = tables.get(key) ?? {
        product: column.data_product_id,
        table: column.table_asset_id,
        columns: [],
      }
      table.columns.push(column.column_asset_id)
      tables.set(key, table)
    }
    const effective = [...tables.values()]
      .sort((a, b) => a.product - b.product || a.table - b.table)
      .map((table) => ({
        data_product_id: table.product,
        table_asset_id: table.table,
        column_asset_ids: table.columns.sort((a, b) => a - b),
      }))
    const customProperties = revision.odcs_document?.customProperties
    return {
      ...revision.odcs_document,
      customProperties: Array.isArray(customProperties)
        ? customProperties.map((entry) =>
            entry === entries[index]
              ? { ...record(entry), value: { ...scopes[index], effective_access: effective } }
              : entry,
          )
        : [],
    }
  })
  const ordered = (value: JsonValue): JsonValue => {
    // Both comparison documents use the same key order and serialization, not invented source line numbers.
    if (Array.isArray(value)) return value.map(ordered)
    if (value !== null && typeof value === 'object')
      return Object.fromEntries(
        Object.keys(value)
          .sort()
          .map((key) => [key, ordered(value[key])]),
      )
    return value
  }
  return {
    baseText: odcsYaml(record(ordered(documents[0]))),
    targetText: odcsYaml(record(ordered(documents[1]))),
    derived: true,
    unavailable: false,
  }
}

export function downloadYaml(yaml: string, filename: string) {
  // Viewing, copying and downloading share one immutable revision serialization.
  const url = URL.createObjectURL(new Blob([yaml], { type: 'application/yaml;charset=utf-8' }))
  const anchor = document.createElement('a')
  anchor.href = url
  anchor.download = filename
  anchor.click()
  setTimeout(() => URL.revokeObjectURL(url), 1000)
}
