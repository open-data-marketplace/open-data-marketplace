import type { LogicalDiagramAttribute } from './logical_diagram_attribute'

export interface LogicalDiagramNode {
  id: string
  logical_entity_id: number
  logical_data_model_id: number
  logical_data_model_code: string
  logical_data_model_name: string
  name: string
  code: string
  definition: string | null
  ordinal: number | null
  attributes: LogicalDiagramAttribute[]
}
