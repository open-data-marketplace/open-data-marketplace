import type { TaxonomyReferenceChoice } from './taxonomy_reference_choice'

export interface TaxonomyImportOptions {
  skip_archaic_terms?: boolean
  references?: TaxonomyReferenceChoice[]
}
