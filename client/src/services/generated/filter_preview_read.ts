import type { FilterPreviewSet } from './filter_preview_set'

export interface FilterPreviewRead {
  target: 'catalog' | 'database' | 'schema' | 'table'
  namespace_label: string
  population: string
  complete: boolean
  notice: string | null
  snapshot_at: string | null
  policy_id: number | null
  policy_revision: number | null
  excluded: FilterPreviewSet
  included: FilterPreviewSet
}
