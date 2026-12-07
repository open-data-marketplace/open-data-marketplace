import type { LogicalDataTypeBrowseSummary } from './logical_data_type_browse_summary'
import type { LogicalEntityBrowseReference } from './logical_entity_browse_reference'

export interface LogicalModelAttributeBrowseItem {
  id: number
  logical_entity_id: number
  name: string
  code: string
  definition: string | null
  ordinal: number | null
  data_type: string | null
  display_type: string | null
  length: number | null
  precision: number | null
  scale: number | null
  is_primary_identifier: boolean
  is_foreign_identifier: boolean
  is_mandatory: boolean
  is_functionally_mandatory: boolean
  is_personal_data: boolean
  gdpr_rating: string | null
  status: "draft" | "published" | "retired"
  logical_data_type: LogicalDataTypeBrowseSummary | null
  entity: LogicalEntityBrowseReference
}
