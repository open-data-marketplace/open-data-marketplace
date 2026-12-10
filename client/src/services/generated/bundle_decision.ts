export interface BundleDecision {
  data_product_id: number
  bundle_asset_id: number
  action: "include" | "exclude"
  reason: string
}
