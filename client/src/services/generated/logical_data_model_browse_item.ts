export interface LogicalDataModelBrowseItem {
  id: number
  name: string
  code: string
  description: string | null
  version: string | null
  status: "draft" | "published" | "retired"
  data_domain?: string | null
  entity_count: number
  attribute_count: number
}
