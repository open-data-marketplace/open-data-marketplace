export interface BulkBusinessTerm {
  name: string
  definition: string
  kind?: "business_term" | "business_object" | "business_attribute"
}
