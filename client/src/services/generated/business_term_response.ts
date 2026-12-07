// OpenAPI schema: BusinessTermResponse
import type { SourceCollection } from './source_collection'
import type { BusinessTermReference } from './business_term_reference'
import type { BusinessConceptOrigin } from './business_concept_origin'
import type { VirtualReferenceUsage } from './virtual_reference_usage'
import type { AuthoritativeConcept } from './authoritative_concept'
import type { ReferenceCollectionContext } from './reference_collection_context'
import type { BusinessTermOverview } from './business_term_overview'

export interface BusinessTermResponse {
  is_imported?: boolean
  referenced_business_concept_id?: number | null
  source_collection?: SourceCollection | null
  kind?: "business_term" | "business_object" | "business_attribute"
  glossary_id: number
  parent_id: number | null
  archived: boolean
  name: string
  definition: string
  status: "draft" | "published"
  business_term_owner_id: number
  id: number
  parent: BusinessTermReference | null
  current: boolean
  version: number
  published_revision_id: number | null
  working_revision_id: number | null
  row_version: number
  created_at: string
  updated_at: string
  local_published_revision_id?: number | null
  origin?: BusinessConceptOrigin | null
  virtual_reference_usage?: VirtualReferenceUsage | null
  original_definition?: string | null
  reference_definition?: string | null
  authoritative_concept?: AuthoritativeConcept | null
  local_context?: ReferenceCollectionContext | null
  overview?: BusinessTermOverview | null
}
