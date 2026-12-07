export interface AssetTypeListItem {
  id: number
  code: string
  name: string
  description: string | null
  icon: string | null
  is_active: boolean
  is_system_default: boolean
  sort_order: number
  created_at: string
  updated_at: string
  asset_count: number
}
