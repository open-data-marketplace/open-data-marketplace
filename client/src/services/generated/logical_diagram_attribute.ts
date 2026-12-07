import type { LogicalDiagramDataType } from './logical_diagram_data_type'

export interface LogicalDiagramAttribute {
  id: number
  handle_id: string
  name: string
  code: string
  definition: string | null
  ordinal: number | null
  data_type: string | null
  display_type: string | null
  length: number | null
  precision: number | null
  scale: number | null
  logical_data_type: LogicalDiagramDataType | null
  is_primary_identifier: boolean
  is_foreign_identifier: boolean
  is_mandatory: boolean
  is_functionally_mandatory: boolean
  is_personal_data: boolean
  gdpr_rating: string | null
}
