import type { DataProductReference } from './data_product_reference'

export interface DataProductRelationshipChanges {
  available: boolean
  unavailable_reason?: string | null
  added?: DataProductReference[]
  removed?: DataProductReference[]
}
