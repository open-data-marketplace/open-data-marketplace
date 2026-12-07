import type { TaxonomyImportIssue } from './taxonomy_import_issue'

export interface TaxonomyImportResult {
  success: boolean
  glossary_id: number
  summary?: string
  error_code?: string | null
  relationship_types_created?: number
  relationship_types_reused?: number
  terms_created?: number
  terms_reused?: number
  relationships_created?: number
  relationships_skipped?: number
  warnings?: TaxonomyImportIssue[]
  errors?: TaxonomyImportIssue[]
}
