import type { AccessPolicyDocumentInput } from '../../services/ducRevisions'

function firstBy<T, K>(rows: T[], key: (row: T) => K) {
  // Retain the first match, just like the original decision lookup on older revisions.
  const index = new Map<K, T>()
  for (const row of rows) {
    const id = key(row)
    if (!index.has(id)) index.set(id, row)
  }
  return index
}

export function productScope(
  document: AccessPolicyDocumentInput | null | undefined,
  productId: number,
) {
  // Stable asset identifiers can recur across products. Keep ordered drafts intact for submission.
  const belongs = (row: { data_product_id: number }) => row.data_product_id === productId
  const columns = document?.columns?.filter(belongs) ?? []
  const filters = document?.row_filters?.filter(belongs) ?? []
  const bundles = document?.bundles?.filter(belongs) ?? []
  return {
    columns,
    filters,
    bundles,
    columnById: firstBy(columns, (row) => row.column_asset_id),
    filterById: firstBy(filters, (row) => row.filter_id),
    bundleById: firstBy(bundles, (row) => row.bundle_asset_id),
    tableById: firstBy(document?.tables?.filter(belongs) ?? [], (row) => row.table_asset_id),
    conditions: document?.product_conditions?.find(belongs)?.conditions ?? [],
  }
}

type Scope = ReturnType<typeof productScope>

export function tableAction(scope: Scope, id: number) {
  // Older contracts without explicit table decisions retain Include access.
  return scope.tableById.get(id)?.action ?? 'include'
}

export function countChanges(
  saved: Scope,
  draft: Scope,
  tables: readonly { table_asset_id: number }[],
) {
  // Compare only bound tables and requested decisions. A removed row restriction also counts.
  let count = 0
  for (const { table_asset_id: id } of tables)
    if (tableAction(saved, id) !== tableAction(draft, id)) count++
  for (const bundle of draft.bundles)
    if (bundle.action !== saved.bundleById.get(bundle.bundle_asset_id)?.action) count++
  for (const column of draft.columns)
    if (JSON.stringify(column) !== JSON.stringify(saved.columnById.get(column.column_asset_id)))
      count++
  for (const id of new Set([...saved.filterById.keys(), ...draft.filterById.keys()]))
    if (JSON.stringify(saved.filterById.get(id)) !== JSON.stringify(draft.filterById.get(id)))
      count++
  // Usage conditions are ordered and may contain more than one identical clause.
  return count + Number(JSON.stringify(saved.conditions) !== JSON.stringify(draft.conditions))
}
