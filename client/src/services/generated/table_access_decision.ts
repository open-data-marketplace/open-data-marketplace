export interface TableAccessDecision {
  data_product_id: number
  table_asset_id: number
  action: "include" | "exclude"
  reason: string
}
