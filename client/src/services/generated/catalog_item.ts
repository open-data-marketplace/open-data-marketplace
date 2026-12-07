import type { Decision } from './decision'

export interface CatalogItem {
  id: number
  name: string
  identity: string
  state: "needs_review" | "included" | "excluded" | "conflicts" | "all"
  decision: Decision
}
