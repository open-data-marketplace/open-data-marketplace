import type { CatalogMatch } from './catalog_match'
import type { CatalogConflict } from './catalog_conflict'

export interface CatalogRulePreview {
  revision: number
  matching: number
  newly_resolved: number
  already_resolved: number
  conflicts: number
  blocked: number
  leaving_assets: number | null
  domain_changes: number | null
  items: CatalogMatch[]
  offset: number
  limit: number
  validation?: CatalogConflict[]
  valid?: boolean
}
