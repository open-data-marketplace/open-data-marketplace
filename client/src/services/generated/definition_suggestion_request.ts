export interface DefinitionSuggestionRequest {
  glossary_id: number
  name: string
  domain_name: string
  domain_description: string
  existing_definition?: string
}
