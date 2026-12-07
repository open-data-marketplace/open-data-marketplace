export interface LogicalImportChange {
  object_type: "entity" | "attribute" | "relationship" | "data_type"
  name: string
  action: "add" | "update" | "remove" | "retain"
}
