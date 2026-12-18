import { expect, it } from 'vitest'
import type { AccessPolicyDocumentInput } from '../../services/ducRevisions'
import { countChanges, productScope } from './scopeComparison'

it('counts removals, disabled decisions and ordered restrictions once per product', () => {
  // Both products reference the same underlying assets and restriction identifiers.
  const table = { data_product_id: 1, table_asset_id: 2, reason: 'Requested' }
  const filter = {
    ...table,
    filter_id: 'region',
    predicate: { op: 'and' as const, arguments: [] },
    referenced_column_asset_ids: [],
  }
  const original: AccessPolicyDocumentInput = {
    row_filters: [{ ...filter, data_product_id: 2 }, filter],
    columns: [{ ...table, column_asset_id: 3, action: 'exclude' }],
    bundles: [{ data_product_id: 1, bundle_asset_id: 4, action: 'exclude', reason: 'Requested' }],
    product_conditions: [{ data_product_id: 1, conditions: ['a', 'b'] }],
  }
  const draft = structuredClone(original)
  const changes = (id: number) =>
    countChanges(productScope(original, id), productScope(draft, id), [table])
  draft.tables = [{ ...table, action: 'include' }]
  expect(changes(1)).toBe(0)
  draft.row_filters?.pop()
  expect(changes(1)).toBe(1)
  draft.product_conditions?.[0].conditions?.reverse()
  draft.tables = [{ ...table, action: 'exclude' }]
  draft.columns = [{ ...table, column_asset_id: 3, action: 'include' }]
  draft.bundles = []
  expect(changes(1)).toBe(4)
  expect(changes(2)).toBe(0)
})

it('preserves first-match lookup and detects nested mask changes', () => {
  // Repeated keys in a historical document must not replace the first requested decision.
  const column = {
    data_product_id: 1,
    table_asset_id: 2,
    column_asset_id: 3,
    action: 'mask' as const,
    reason: 'Requested',
    parameters: { replacement: 'x' },
  }
  const saved = productScope({ columns: [column, { ...column, action: 'exclude' }] }, 1)
  const edit = structuredClone(column)
  const draft = productScope({ columns: [edit] }, 1)
  expect(countChanges(saved, draft, [])).toBe(0)
  edit.parameters.replacement = 'y'
  expect(countChanges(saved, draft, [])).toBe(1)
})
