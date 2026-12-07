export interface MarketplaceRecentActivityResponse {
  user_id: number
  entity_type: "data_product" | "business_term" | "domain" | "glossary" | "use_case"
  entity_id: number
  event_type: "view" | "open" | "favorite" | "search_click"
  id: number
  timestamp: string
  entity_name: string | null
  glossary_id: number | null
}
