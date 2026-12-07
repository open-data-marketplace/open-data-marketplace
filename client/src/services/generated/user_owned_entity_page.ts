import type { UserOwnedEntitySummary } from './user_owned_entity_summary'

export interface UserOwnedEntityPage {
  collection: "data-products" | "use-cases" | "data-assets" | "glossaries" | "business-terms" | "source-systems"
  items: UserOwnedEntitySummary[]
  total: number
  offset: number
  limit: number
}
