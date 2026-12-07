import type { TaxonomyTermPreview } from './taxonomy_term_preview'
import type { TaxonomyRelationshipTypePreview } from './taxonomy_relationship_type_preview'
import type { TaxonomyRelationshipPreview } from './taxonomy_relationship_preview'
import type { TaxonomyPropertyPreview } from './taxonomy_property_preview'
import type { TaxonomyExternalReference } from './taxonomy_external_reference'

export interface TaxonomyImportPreview {
  terms: TaxonomyTermPreview[]
  relationship_types: TaxonomyRelationshipTypePreview[]
  relationships: TaxonomyRelationshipPreview[]
  properties?: TaxonomyPropertyPreview[]
  external_references?: TaxonomyExternalReference[]
}
