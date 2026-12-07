export interface FilterPreview {
  filter_id: string
  data_product_id: number
  table_asset_id: number
  where_preview: string
  parameters: Record<string, string | number | boolean | null>
}
