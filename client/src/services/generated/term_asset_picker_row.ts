export interface TermAssetPickerRow {
  id: number
  name: string
  qualified_name: string | null
  asset_type_id: number
  asset_type: string
  asset_type_code: string
  can_remove: boolean
}
