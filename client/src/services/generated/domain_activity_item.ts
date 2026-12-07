export interface DomainActivityItem {
  id: number
  operation: "create" | "update" | "delete"
  timestamp: string
  actor_name: string
  actor_username: string | null
  actor_user_id: number | null
  entity_type: "data_product" | "business_term" | "domain" | "glossary" | "use_case"
  entity_id: number
  entity_name: string | null
}
