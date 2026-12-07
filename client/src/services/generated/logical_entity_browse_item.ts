export interface LogicalEntityBrowseItem {
  id: number
  logical_data_model_id: number
  name: string
  code: string
  definition: string | null
  status: "draft" | "published" | "retired"
  ordinal: number | null
  attribute_count: number
  primary_identifier_attribute_count: number
  foreign_identifier_attribute_count: number
}
