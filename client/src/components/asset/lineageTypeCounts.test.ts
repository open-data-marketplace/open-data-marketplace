import { describe, expect, it } from 'vitest'
import { lineageTypeCounts } from './lineageTypeCounts'
const table = { asset_type: { id: 1, code: 'table', name: 'Table', icon: null } }
const view = { asset_type: { id: 2, code: 'view', name: 'View', icon: null } }
describe('lineage lane counts', () => {
  it('does not label a mixed table/view lane as tables', () => {
    // A view-to-table cycle can put both kinds in the same graph lane.
    expect(lineageTypeCounts([view, table, view])).toBe('1 table · 2 views')
  })
  it('reports the actual remaining kind after filtering', () => {
    // Search summaries describe visible nodes rather than the first hidden node's kind.
    expect(lineageTypeCounts([view])).toBe('1 view')
    expect(lineageTypeCounts([])).toBe('')
  })
})
