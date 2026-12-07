import type { LogicalDataModelBrowseContext } from './logical_data_model_browse_context'
import type { LogicalEntityBrowseReference } from './logical_entity_browse_reference'
import type { LogicalAttributeBrowseItem } from './logical_attribute_browse_item'

export interface LogicalAttributeBrowsePage {
  model: LogicalDataModelBrowseContext
  entity: LogicalEntityBrowseReference
  items: LogicalAttributeBrowseItem[]
  total: number
  offset: number
  limit: number
}
