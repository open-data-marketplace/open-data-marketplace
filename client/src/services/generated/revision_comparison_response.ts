import type { ComparedRevision } from './compared_revision'
import type { TextFieldChange } from './text_field_change'
import type { PropertyChange } from './property_change'
import type { DataProductRelationshipChanges } from './data_product_relationship_changes'
import type { TermRelationshipChanges } from './term_relationship_changes'

export interface RevisionComparisonResponse {
  business_term_id: number
  older: ComparedRevision
  newer: ComparedRevision | null
  name: TextFieldChange | null
  definition: TextFieldChange | null
  kind?: TextFieldChange | null
  properties: PropertyChange[]
  data_product_relationships: DataProductRelationshipChanges | null
  term_relationships?: TermRelationshipChanges | null
  changed_field_count: number
}
