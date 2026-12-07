import type { LogicalDataModelBrowseContext } from './logical_data_model_browse_context'
import type { LogicalEntityBrowseItem } from './logical_entity_browse_item'

export interface LogicalEntityBrowsePage {
  model: LogicalDataModelBrowseContext
  items: LogicalEntityBrowseItem[]
  total: number
  offset: number
  limit: number
}
