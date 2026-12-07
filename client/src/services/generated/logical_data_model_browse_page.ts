import type { LogicalDataModelBrowseItem } from './logical_data_model_browse_item'
import type { LogicalDataModelBrowseSummary } from './logical_data_model_browse_summary'
import type { LogicalDataModelBrowseFilters } from './logical_data_model_browse_filters'

export interface LogicalDataModelBrowsePage {
  items: LogicalDataModelBrowseItem[]
  total: number
  offset: number
  limit: number
  summary: LogicalDataModelBrowseSummary
  filters: LogicalDataModelBrowseFilters
}
