import type { TaxonomyImportResult } from './generated/taxonomy_import_result'
import { apiFetch } from './auth'
import type { TaxonomyImportValidationResponse as TaxonomyImportValidation } from './generated/taxonomy_import_validation_response'
import type { TaxonomyImportOptions } from './generated/taxonomy_import_options'
export type { TaxonomyImportOptions } from './generated/taxonomy_import_options'
export type { TaxonomyReferenceChoice } from './generated/taxonomy_reference_choice'

export type { TaxonomyImportIssue } from './generated/taxonomy_import_issue'
export type { TaxonomyTermPreview } from './generated/taxonomy_term_preview'
export type { TaxonomyRelationshipPreview } from './generated/taxonomy_relationship_preview'
export type { TaxonomyRelationshipTypePreview } from './generated/taxonomy_relationship_type_preview'
export type { TaxonomyImportPreview } from './generated/taxonomy_import_preview'
export type { TaxonomyImportResult } from './generated/taxonomy_import_result'
export type { TaxonomyImportValidationResponse as TaxonomyImportValidation } from './generated/taxonomy_import_validation_response'

export class TaxonomyImportApiError extends Error {
  constructor(readonly payload: unknown) {
    const summary =
      typeof payload === 'object' && payload !== null && 'summary' in payload
        ? payload.summary
        : null
    const detail =
      typeof payload === 'object' && payload !== null && 'detail' in payload ? payload.detail : null
    super(
      typeof summary === 'string'
        ? summary
        : typeof detail === 'string'
          ? detail
          : 'Taxonomy import failed.',
    )
  }
}

async function uploadTaxonomy<T>(
  glossaryId: number,
  file: File,
  action: 'validate' | 'import',
  options: TaxonomyImportOptions,
  previewToken?: string,
): Promise<T> {
  const form = new FormData()
  form.append('file', file)
  form.append('options', JSON.stringify(options))
  if (previewToken) form.append('preview_token', previewToken)
  const response = await apiFetch(
    `/glossaries/${glossaryId}/taxonomy-import${action === 'validate' ? '/validate' : ''}`,
    { method: 'POST', body: form, credentials: 'same-origin' },
  )
  const payload: unknown = await response.json()
  if (!response.ok) {
    throw new TaxonomyImportApiError(payload)
  }
  return payload as T
}

export const validateTaxonomyImport = (
  glossaryId: number,
  file: File,
  options: TaxonomyImportOptions,
) => uploadTaxonomy<TaxonomyImportValidation>(glossaryId, file, 'validate', options)

export const importTaxonomy = (
  glossaryId: number,
  file: File,
  options: TaxonomyImportOptions,
  previewToken: string,
) => uploadTaxonomy<TaxonomyImportResult>(glossaryId, file, 'import', options, previewToken)
