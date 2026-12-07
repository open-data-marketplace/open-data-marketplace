import type { TaxonomyImportOptions } from './taxonomy_import_options'
import type { TaxonomyImportIssue } from './taxonomy_import_issue'
import type { TaxonomyImportPreview } from './taxonomy_import_preview'

export interface TaxonomyImportValidationResponse {
  success: boolean
  glossary_id: number
  filename: string
  summary: string
  error_code?: string | null
  preview_token?: string | null
  options?: TaxonomyImportOptions
  classes_discovered?: number
  new_terms?: number
  existing_terms?: number
  relationship_types_discovered?: number
  new_relationship_types?: number
  existing_relationship_types?: number
  relationships_to_create?: number
  existing_relationships_to_skip?: number
  warnings?: TaxonomyImportIssue[]
  errors?: TaxonomyImportIssue[]
  preview?: TaxonomyImportPreview
}
