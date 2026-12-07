export interface AssetDefinitionRow {
  row: number
  global_asset_name: string
  current_description: string | null
  description: string | null
  action: "changed" | "unchanged" | "blank"
}
