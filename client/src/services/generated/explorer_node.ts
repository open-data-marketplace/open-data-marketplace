import type { SourceCollection } from './source_collection'
import type { BusinessConceptOrigin } from './business_concept_origin'

export interface ExplorerNode {
  id: string
  object_id: number
  kind: string
  lane: "business" | "logical" | "physical" | "product" | "use_case"
  name: string
  definition?: string | null
  business_objective?: string | null
  context?: string | null
  status?: string | null
  qualified_name?: string | null
  parent?: string | null
  source_system?: string | null
  data_type?: string | null
  version?: string | null
  domain?: string | null
  owner?: string | null
  route?: string | null
  collection?: SourceCollection | null
  data_domain?: SourceCollection | null
  is_imported?: boolean
  referenced_business_concept_id?: number | null
  origin?: BusinessConceptOrigin | null
  adopted_collections?: SourceCollection[]
  archived?: boolean
  branch_ids?: string[]
}
