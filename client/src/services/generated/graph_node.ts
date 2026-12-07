export interface GraphNode {
  id: number
  name: string
  kind?: "business_term" | "business_object" | "business_attribute"
  definition_preview: string
  glossary_id: number
  glossary_name: string
  published_revision_id: number
  is_root: boolean
  distance_from_root: number | null
  belongs_to_selected_glossary?: boolean
  is_external_context?: boolean
  more_neighbors: number
}
