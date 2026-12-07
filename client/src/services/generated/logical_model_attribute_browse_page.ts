import type { LogicalDataModelBrowseContext } from './logical_data_model_browse_context'
import type { LogicalEntityBrowseReference } from './logical_entity_browse_reference'
import type { LogicalModelAttributeBrowseItem } from './logical_model_attribute_browse_item'

export interface LogicalModelAttributeBrowsePage {
  model: LogicalDataModelBrowseContext
  selected_entity: LogicalEntityBrowseReference | null
  items: LogicalModelAttributeBrowseItem[]
  total: number
  offset: number
  limit: number
}
