export interface CatalogMatch {
  id: number
  name: string
  before: "needs_review" | "included" | "excluded" | "conflicts" | "all"
  after: "needs_review" | "included" | "excluded" | "conflicts" | "all"
  explanation: string[]
}
