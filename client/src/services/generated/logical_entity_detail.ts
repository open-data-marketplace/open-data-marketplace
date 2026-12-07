import type { LogicalDetailModel } from './logical_detail_model'
import type { LogicalDetailMappingPage } from './logical_detail_mapping_page'

export interface LogicalEntityDetail {
  can_edit_links?: boolean
  model: LogicalDetailModel
  business_mappings: LogicalDetailMappingPage
  physical_mappings: LogicalDetailMappingPage
  created_at: string
  updated_at: string
  id: number
  logical_data_model_id: number
  name: string
  code: string
  definition: string | null
  status: 'draft' | 'published' | 'retired'
  ordinal: number | null
  attribute_count: number
  primary_identifier_attribute_count: number
  foreign_identifier_attribute_count: number
}
