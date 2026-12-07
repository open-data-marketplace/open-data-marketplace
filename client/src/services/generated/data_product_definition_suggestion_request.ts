export interface DataProductDefinitionSuggestionRequest {
  product_id?: number | null
  domain_id: number
  name: string
  domain_name: string
  domain_description: string
  existing_definition?: string
}
