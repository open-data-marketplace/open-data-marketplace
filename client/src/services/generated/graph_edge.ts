export interface GraphEdge {
  id: number
  source_term_id: number
  target_term_id: number
  relationship_type_id: number
  type_key: string
  type_label: string
  type_inverse_label: string | null
  owning_glossary_id: number
  is_critical?: boolean
  direction: "outgoing" | "incoming" | "indirect"
}
