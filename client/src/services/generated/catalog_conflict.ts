import type { CatalogConflictRule } from './catalog_conflict_rule'

export interface CatalogConflict {
  code: string
  message: string
  rules?: CatalogConflictRule[]
  example_catalogs?: string[]
  possible_name?: string | null
  blocking?: boolean
}
