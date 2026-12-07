export interface LogicalDataModelBrowseContext {
  id: number
  name: string
  code: string
  status: "draft" | "published" | "retired"
  entity_count: number
  attribute_count: number
}
