export interface LogicalRepresentationOption {
  id: number
  name: string
  kind: 'logical_data_model' | 'logical_entity' | 'logical_attribute'
  model_id: number
  context: string | null
}
