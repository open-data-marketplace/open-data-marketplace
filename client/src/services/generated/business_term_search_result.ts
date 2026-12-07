import type { SourceCollection } from './source_collection'

export interface BusinessTermSearchResult {
  is_imported?: boolean
  referenced_business_concept_id?: number | null
  source_collection?: SourceCollection | null
  id: number
  glossary_id: number
  name: string
  definition_preview: string
}
