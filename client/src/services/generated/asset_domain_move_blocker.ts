export interface AssetDomainMoveBlocker {
  kind: "product" | "term" | "assignment"
  id: number
  name: string
}
