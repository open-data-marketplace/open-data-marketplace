import type { LogicalDetailMapping } from './logical_detail_mapping'

export interface LogicalDetailMappingPage {
  items: LogicalDetailMapping[]
  total: number
  offset: number
  limit: number
}
