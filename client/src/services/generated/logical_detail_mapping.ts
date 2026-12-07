export interface LogicalDetailMapping {
  id: number
  name: string
  kind: "business_object" | "business_attribute" | "table" | "view" | "column"
  context: string | null
  qualified_name: string | null
  mapping_type: "EXACT" | "PARTIAL" | "SPECIALIZATION" | "GENERALIZATION" | "DERIVED" | "UNSPECIFIED"
}
